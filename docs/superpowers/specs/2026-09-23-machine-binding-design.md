# 证书机器绑定（machineBinding / machineCodes）— 设计

日期：2026-09-23
状态：待实现
前置：`2026-09-23-license-format-design.md`（许可证格式对齐）已完成

## 1. 背景

CRM 已能签发下游 `ofdconvert-license-core` 可验签的 `license.lic`。但许可证目前**不与任何机器绑定**——
一份许可证可以被复制到任意服务器使用。下游早已支持机器绑定，只是 CRM 侧没有采集与签发的入口。

本次在证书申请环节补上「绑定方式」，并让机器码跟着客户走，避免续期时重抄。

## 2. 下游契约（源码为准）

依据 `ofdconvert-license-core/src/main/java/org/ofdrw/license/LicenseVerifier.java:44-61`：

```java
String binding = claims.getMachineBinding() == null ? "" : claims.getMachineBinding().trim();
if (binding.isEmpty() || "none".equalsIgnoreCase(binding)) {
    // 未声明绑定或显式不绑定：跳过机器校验
} else if (claims.isMachineBindingStrict()) {        // "strict"，忽略大小写且 trim
    if (claims.getMachineCodes().isEmpty()) {
        return invalid(LicenseState.MALFORMED, "声明严格绑定但未指定机器码");
    }
    if (!containsIgnoreCase(claims, machineCode)) {
        return invalid(LicenseState.MACHINE_MISMATCH, "授权文件与当前机器不匹配");
    }
} else {
    return invalid(LicenseState.MALFORMED, "未知的 machineBinding 取值");
}
```

三条硬约束：

1. `machineBinding` 只允许**缺省/空/null/`none`（不绑定）**或 **`strict`（严格绑定）**。
   任何其它非空取值 → `MALFORMED`。**CRM 必须只写这两个值之一，绝不透传用户输入的任意字符串。**
2. `strict` 时 `machineCodes` **必须非空**，否则同样是 `MALFORMED`。
3. 机器码比对**忽略大小写**，列表内**任一命中即通过**。

`LicenseClaims` 字段：`machineBinding: String`、`machineCodes: List<String>`；
类级 `@JsonInclude(NON_NULL)`——null 字段不序列化，故「不绑定」应当**整体省略这两个键**。

## 3. 目标 / 非目标

**目标**

1. 客户上维护一组机器码（该客户服务器的已知机器码）。
2. 申请证书时可选绑定方式；选严格绑定时，机器码从所选客户带出、可临时修改。
3. 签发的 `license.lic` 携带正确的 `machineBinding` / `machineCodes`。
4. 存量证书不受影响（无绑定字段 → 载荷里不出现这两个键）。

**非目标**

1. 不做机器码历史、多服务器分组、机器码变更审批。
2. 不做联网实时校验或吊销（离线许可证固有限制，下游已知）。
3. 不改动下游任何代码。

## 4. 关键设计决策

### 4.1 证书快照，而非签发时读客户

机器码存在客户上作为**默认值来源**，但证书**快照**自己的 `machine_binding` 与 `machine_codes`。

理由：

- **可审计**：签了什么，库里就是什么。事后修改客户的机器码不会改变一张 `pending` 证书将来会签出的内容。
- **一致性**：与 `product_code` 采用同一套语义（证书是快照，不是引用）。
- **低耦合**：`build_license_claims(cert, signing_key, issued_at)` 继续只读证书字段，不引入对
  `cert.customer` 关系是否已加载的隐性依赖。

代价：同一份机器码在客户与证书上各存一份。这是刻意的冗余——客户那份是"默认值"，证书那份是"签发事实"。

### 4.2 「不绑定」存 NULL，不存 `'none'`

下游把缺省、空、`none` 一视同仁。CRM 侧只保留一个非空取值 `'strict'`，
「不绑定」一律用 `NULL`，避免出现"哪个假值才算不绑"的歧义。

## 5. 数据模型

```
customers.machine_codes       TEXT NULL          -- JSON 字符串数组，申请时预填
certificates.machine_binding  VARCHAR(20) NULL   -- NULL（不绑定）| 'strict'
certificates.machine_codes    TEXT NULL          -- JSON 字符串数组，签发时快照
```

三列均可空，由 `app/database.py` 的 `auto_migrate_columns()` 在启动时自动补齐，无需手写迁移 SQL。

JSON 以 `TEXT` 存储而非独立表：机器码是个位数的小列表，随证书一起读写，独立表只会增加连接成本
（与既有 `cert_product_names` 设置项的处理方式一致）。

## 6. 载荷映射

在 `app/services/license_claims.py` 的 `build_license_claims` 中追加：

```
machine_binding 为 NULL / 空串 / 'none'   → 不写 machineBinding，也不写 machineCodes
machine_binding == 'strict'                → "machineBinding": "strict"
                                             "machineCodes": [非空数组]
其它取值                                    → 抛 ValueError（防御性）
```

按 §4.2，CRM 只会写入 `NULL` 或 `'strict'` 两种值。映射层仍然把「空串」与 `'none'`
一并归入不绑定，是为了容忍手工改库或历史数据留下的写法——**不要**因此就在写入路径上
接受它们。写入侧只认下拉的两个取值。

规则：

- 只在 `strict` 时输出这两个键；不绑定时**两个键都不出现**（对齐 `NON_NULL` 语义）。
- `strict` 且机器码列表为空 → 抛 `ValueError`，签发端点映射为 HTTP 400。
  **绝不静默签出一个必被下游判 `MALFORMED` 的许可证**——与 `product_code` 同款"早失败"。
- 机器码在写入载荷前逐项 `strip()`，丢弃空项；去重时按**忽略大小写**比较（与下游比对语义一致），
  保留首次出现的原始写法。
- 不校验机器码的格式或长度——下游只做忽略大小写的字符串比对，CRM 凭空加格式约束只会误伤。

## 7. UI

### 7.1 客户新增/编辑弹窗

新增一栏「服务器机器码」，是一个可增删的字符串列表（与设置页现有的产品/收款方列表同款交互）。
留空表示该客户未登记机器码。

### 7.2 证书申请表单

- 新增「绑定方式」下拉：**不绑定（默认）** / **严格绑定**。
- 仅当选择「严格绑定」时才展开机器码列表：
  - 切换或选择关联客户时，用该客户的 `machine_codes` 预填，**可临时修改**（快照进证书）。
  - 未关联客户（手动填医院名）时列表为空，需手工录入。
- 校验：选择严格绑定后机器码列表为空 → 提交前即拦截，给出明确提示
  （与产品代码一致：不让用户提交一个注定签发失败的申请）。

### 7.3 不做

不在证书列表/详情里新增绑定信息展示（YAGNI；如后续需要再说）。

## 8. 必须枚举的读写点

上一轮 `product_code` 因未枚举消费者，在执行中陆续暴露了 4 处遗漏
（创建、序列化、续期、前端）。本次在开工前先列清单，并作为实施计划的验收项：

| # | 读写点 | 位置 | 说明 |
|---|---|---|---|
| 1 | 新建证书时落库 | `app/api/certificates.py` `create_certificate` | 把绑定方式与机器码写进 `Certificate(...)` |
| 2 | 续期复制 | `app/api/certificates.py` `renew_certificate` | **上次就漏在这里**：必须复制两个字段 |
| 3 | 响应构造 | `app/api/certificates.py` `_cert_to_response` | **刻意不改**：§7.3 不展示绑定信息，故 `CertificateResponse` 不新增这两个字段。上一轮 `product_code` 的教训是"加了字段却忘了接线"，这次是"不需要展示就不要加字段"——避免多一个恒为 `None` 的死字段。 |
| 4 | 重建迁移列清单 | `app/database.py` `_migrate_certificate_customer_optional` | 硬编码的 `CREATE`/`INSERT` 列清单要带上新列 |
| 5 | 载荷输出 | `app/services/license_claims.py` `build_license_claims` | 条件输出两个键 |
| 6 | 前端申请表单 | `frontend/src/views/Certificates.vue` | 绑定方式下拉 + 机器码列表 + 预填 + 提交体 |
| 7 | 前端客户弹窗 | `frontend/src/views/Customers.vue` | 机器码列表的增删与读写 |
| 8 | 回填脚本 | `app/scripts/reissue_licenses.py` | 存量证书无绑定 → 重签时保持无绑定，不报错 |

## 9. 测试

1. **载荷单元测试**（`tests/test_license_claims.py` 扩展）：
   - 不绑定时载荷中**不存在** `machineBinding` / `machineCodes` 两个键（断言 `not in`，不是 `is None`）
   - `strict` 时输出 `machineBinding == "strict"` 且 `machineCodes` 为预期数组
   - `strict` 且机器码为空 → 抛 `ValueError`
   - 机器码去重按忽略大小写、空项被丢弃
2. **签发链路**：`approve_certificate` 对一张 strict 证书签出的载荷含正确的两个键。
3. **续期回归**：`renew_certificate` 产出的证书继承绑定方式与机器码
   （对照 `test_renewal_preserves_product_code` 的写法）。
4. **端到端 JDK 验收**：用真实 `LicenseVerifier` 验证——
   - 不绑定证书：`VALID`
   - strict 证书 + 命中机器码：`VALID`
   - strict 证书 + 不匹配机器码：`MACHINE_MISMATCH`

   注意「strict 但机器码为空」**不在 JDK 验收范围内**：CRM 在签发时就会抛 `ValueError` 拒绝产出
   这样一份许可证，所以无法用 CRM 生成该输入。该情形由第 1 项 Python 侧单测覆盖，
   JDK 侧不重复验证下游自身的 `MALFORMED` 行为。

## 10. 风险

| 风险 | 说明 | 应对 |
|---|---|---|
| 机器码填错 | 忽略大小写比对仍要求内容一致，抄错即 `MACHINE_MISMATCH`，且离线许可证无法远程纠正 | 客户级存储 + 申请时带出，减少重复抄写；签发前的 JDK 验收覆盖命中/不命中两条路径 |
| 绑定方式取值被写脏 | 写入 `strict` 之外的任意值 → 下游 `MALFORMED` | CRM 侧只接受下拉的两个取值；服务端同样白名单校验，不透传自由文本 |
| 客户改码影响面 | 修改客户机器码后，已签发证书不受影响（快照），但新申请会带出新值 | 这是刻意的：证书是签发事实，客户是可编辑的默认值。已在 §4.1 说明 |
| 存量证书 | 无绑定字段 | 重签时保持无绑定，载荷不出现这两个键；已列入 §8 第 8 项 |
