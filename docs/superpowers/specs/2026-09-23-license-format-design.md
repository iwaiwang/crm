# license.lic 格式对齐 ofdconvert-license-core — 设计

日期：2026-09-23
状态：待实现

## 1. 背景

CRM 证书管理模块签发的 `license.lic` 在 `ofdconvert-license-core` 的验签工具中无法通过。
问题不在密钥或签名本身——用同一对密钥按正确方式验签是通过的——而在**编码方式与载荷字段命名**与消费方不符。

权威依据（以源码为准，非转述）：

| 文件 | 作用 |
|---|---|
| `ofdconvert-license-core/src/main/java/org/ofdrw/license/LicenseVerifier.java` | 服务端验签实现 |
| `ofdconvert-license-core/src/main/java/org/ofdrw/license/LicenseClaims.java` | 载荷字段定义 |
| `ofdconvert-license-core/src/main/java/org/ofdrw/license/LicenseEnvelope.java` | 信封字段定义 |
| `ofdconvert-license-tool/src/main/java/org/ofdrw/license/tool/sign/LicenseIssuer.java` | 签发端参考实现（格式基准） |

### 1.1 问题一：Base64 字母表

`LicenseVerifier.java:100-101` 用 `Base64.getUrlDecoder()` 解码 `payload` 与 `signature`；
`LicenseIssuer.java:61` 用 `Base64.getUrlEncoder().withoutPadding()` 编码。

CRM 当前用标准 Base64（含 `+`、`/`、`==`）。实测：

```
标准 Base64 串 "Lw53g6SFfVhl+1v8/elP" 交给 getUrlDecoder()
  -> java.lang.IllegalArgumentException: Illegal base64 character 2b
```

该异常在 `parseAndVerifySignature` 末尾被 `catch (Exception e) { return null; }` 吞掉，
调用方只能得到「签名无效或授权文件损坏」。注意 `verify()` 另有一层前置校验（`LicenseVerifier.java:34-39`），
会报更准确的 `MALFORMED / 授权文件 Base64 格式无效`；签发工具的验证页走的是前者。

### 1.2 问题二：载荷字段命名

`LicenseClaims` 用 camelCase，CRM 当前用 snake_case 且部分键名不同。
消费方 `@JsonIgnoreProperties(ignoreUnknown = true)`，未识别的键被静默忽略——
因此旧载荷里 `is_permanent`、`serial` 不会报错，但**必需字段全部落空**，
`verify()` 第 45 行的 `PRODUCT.equals(claims.getProduct())` 直接判 `PRODUCT_MISMATCH`。

### 1.3 问题三：日期必须是完整时刻

`LicenseVerifier.java:63-64` 用 `Instant.parse()` 解析 `notBefore` / `expiresAt`。
CRM 当前写的是 `start_date.isoformat()` 产生的纯日期。实测：

```
Instant.parse("2027-09-23")            -> DateTimeParseException: could not be parsed at index 10
Instant.parse("2027-09-23T00:00:00Z")  -> OK
```

即使修好前两条，纯日期仍会在 `verify()` 第 75-76 行被判 `MALFORMED / 授权时间格式无效`。

## 2. 目标 / 非目标

**目标**

1. CRM 签发的 `license.lic` 能通过 `LicenseVerifier` 的完整校验。
2. 载荷只包含 `LicenseClaims` 已定义的字段。
3. 已签发的存量证书可通过一次性回填修复，客户无需重新申请。

**非目标**

1. 不实现机器绑定（`machineBinding` / `machineCodes`）。
2. 不实现 `features` 能力开关。
3. 不让 `maxConcurrency` 可配（固定为 1，见 §3.4）。
4. 不改动 CRM 的审批流、证书生命周期或吊销逻辑。

## 3. 格式规范

### 3.1 信封

```json
{
  "format": "pyxis-license",
  "version": 3,
  "algorithm": "RS256",
  "key_fingerprint": "SHA256:2E:65:...",
  "payload": "<base64url，无填充>",
  "signature": "<base64url，无填充>"
}
```

`LicenseEnvelope` 只声明 `payload` 与 `signature`，且带 `@JsonIgnoreProperties(ignoreUnknown = true)`，
所以 CRM 自留的 `format` / `version` / `algorithm` / `key_fingerprint` 对消费方无副作用，予以保留作为 CRM 侧溯源信息。

信封的 `key_fingerprint` 与载荷的 `keyId` **同源**（都是签发公钥的 SHA-256 指纹），
但位置与用途不同：前者在信封里供 CRM 与人工比对，后者是 `LicenseClaims` 声明字段。
两者取值相同，不是冲突。载荷内**不再**出现名为 `key_fingerprint` 的键。

`version` 由 2 升为 3，用于区分「修复前/修复后」签发的许可证。该字段消费方不读。

### 3.2 载荷

```json
{
  "licenseId":      "<cert.id>",
  "customerId":     "<cert.customer_id>",
  "customerName":   "<cert.customer_name>",
  "product":        "<cert.product_code>",
  "issuedAt":       "2026-09-23T08:08:21.707798Z",
  "notBefore":      "2026-09-23T00:00:00Z",
  "expiresAt":      "2027-09-23T23:59:59.999999Z",
  "keyId":          "<signing_key.fingerprint>",
  "maxConcurrency": 1
}
```

字段映射表：

| LicenseClaims 字段 | CRM 来源 | 说明 |
|---|---|---|
| `licenseId` | `certificates.id` | |
| `customerId` | `certificates.customer_id` | 为空则**省略该键** |
| `customerName` | `certificates.customer_name` | 为空则省略 |
| `product` | `certificates.product_code` | 为空时报错，见 §4 |
| `issuedAt` | 签发时刻 | `datetime.now(timezone.utc)`，ISO-8601 |
| `notBefore` | `certificates.start_date` | UTC 日界 `T00:00:00Z` |
| `expiresAt` | `certificates.end_date` | UTC 日界 `T23:59:59.999999Z`；**永久证书省略该键** |
| `keyId` | `certificate_signing_keys.fingerprint` | |
| `maxConcurrency` | 常量 `1` | |

被移除的旧字段：`serial`、`is_permanent`、`key_fingerprint`（载荷内那份）。
三者都不在 `LicenseClaims` 中。`LicenseClaims` 类注释明确要求载荷保持最小，
以兼容「未知字段即失败」的老构建解析方，因此不保留任何额外键。
`cert_serial` 与 `is_permanent` 仍完整保存在 CRM 数据库中。

### 3.3 日期与时区

证书的 `start_date` / `end_date` 是无时区日期。统一按 **UTC 日界**转换：

- `notBefore` = `start_date` 当天 `00:00:00Z`
- `expiresAt` = `end_date` 当天 `23:59:59.999999Z`

已知代价：UTC+8 环境下，实际生效时间比本地日界晚 8 小时，失效时间早 8 小时。
选择 UTC 日界是为了让转换确定、无时区配置依赖。如需本地日界语义，另立需求。

永久证书：`is_permanent == true` 时完全省略 `expiresAt` 键。
`verify()` 第 64、68 行对 null 值不做有效期校验，即「无到期时间」。

### 3.4 maxConcurrency

`verify()` 第 71 行要求 `maxConcurrency >= 1`。CRM 无并发概念，固定写 `1` 并**显式出现在载荷中**，
不依赖 `LicenseClaims` 的字段初始值。

## 4. product_code

`LicenseVerifier.java:13` 将 `PRODUCT = "ofdconvert-standalone"` 写死，第 45 行硬校验。
CRM 的产品名是每个证书自由填写的（`cert_product_names` 设置项），二者语义不同，需要一层映射。

**设计**：证书上快照产品代码，签发时不查配置。

1. `certificates` 表新增列 `product_code VARCHAR(50)`。
2. `cert_product_names` 设置项由 `["名称"]` 升级为 `[{"name": "名称", "code": "代码"}]`。
3. `GET /api/certificates/products` 的响应由 `list[str]` 改为 `[{"name", "code"}]`。
4. 证书申请表单的产品下拉框：`v-model` 绑定选中项，同时写入 `product_name` 与 `product_code`。
5. 签发时 `product = cert.product_code`。**为空则直接报错**（HTTP 400），不静默兜底——
   缺 `product_code` 的许可证必然被消费方判 `PRODUCT_MISMATCH`，早失败优于发出去再返工。

选择快照到证书列而非查配置表，是为了让已发出的许可证可审计、可复现：
后续修改配置不会改变历史证书的签发结果。

## 5. 代码结构

保持分层，让格式层不含业务语义：

- `app/services/certificate_service.py` — 纯格式/密码学层。
  现签名 `create_license_file(encrypted_private_key, fingerprint, payload)` **参数顺序调整为
  `create_license_file(payload: dict, fingerprint: str, encrypted_private_key: str) -> str`**，
  只负责「把给定 dict 按规范序列化、签名、base64url 编码成信封」。
  调用点共 3 处，需一并更新：`app/api/certificates.py:437`（签发）、
  `tests/test_certificate_service.py:54`、`tests/test_certificate_service.py:78`。
- 新增 `build_license_claims(cert, signing_key) -> dict`（置于 `certificate_service.py` 或独立的
  `app/services/license_claims.py`）——承担 §3.2 的映射与 §3.3 的日期转换，可独立单测。

序列化参数：`json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`。
签名覆盖的正是这串字节，验签方按原字节验签，**因此键序与缩进不影响正确性**，此处的
`sort_keys` 只为确定性输出。

## 6. 回填

新增 `scripts/reissue_licenses.py`，遵循现有 `scripts/` 约定（`backup.sh`、`restore.sh`、`safe-deploy.sh`）：

- `--dry-run` 列出将被处理的证书，不写库
- `--apply` 执行重签
- 处理范围：`license_version == 2 AND status == 'active'`
- 动作：`build_license_claims` → `create_license_file` → 覆盖 `license_file`，`license_version` 置 3
- 幂等：已是 3 的跳过
- 不动任何业务字段（有效期、状态、客户、审批人），只重新编码许可证

回填可执行的依据：签发私钥以 AES-256-GCM 加密存储于 `certificate_signing_keys.encrypted_private_key`，
主密钥在 `data/cert_encryption.key`，可解密。回填不改变密钥。

## 7. 测试

1. **修复现存失败用例**：`tests/test_certificate_service.py::test_final_approval_uses_active_fixed_signing_key`
   当前因 `customer_name` NOT NULL 而失败（构造 `Certificate` 时未设该字段）。与本次改动无关，但挡着测试套件。
2. **新增断言**（对齐消费方约束，而非自验自）：
   - `payload` 与 `signature` 能被 `Base64.getUrlDecoder()` 解码（等价：Python 侧用 `base64.urlsafe_b64decode` + 补齐填充）
   - 编码串不含 `=` 填充
   - 载荷键名恰为 `LicenseClaims` 的 camelCase 集合，无多余键
   - `notBefore` / `expiresAt` 能被 `Instant.parse()` 解析
   - 永久证书的载荷中不含 `expiresAt` 键
3. **端到端**：用本机 JDK 直接调用 `LicenseVerifier` 验证一份真实签发的 `license.lic`，
   断言返回 `VALID` 而非任一 `invalid(...)`。本机已具备 OpenJDK 25。

## 8. 验收标准

1. 新签发的 `license.lic` 经 `LicenseVerifier.verify()` 返回有效快照。
2. 永久证书与限期证书两种路径均通过。
3. 回填后，存量 active 证书的许可证同样通过校验。
4. 后端测试套件全绿。
5. 签发工具的验证页对同一份文件显示「验证通过」。

## 9. 风险

| 风险 | 说明 | 应对 |
|---|---|---|
| 旧许可证失效 | 已发到客户手中的 v2 许可证仍无法验签 | 回填重签 + 重新下载；`.lic` 是纯文件，替换即生效 |
| 时区偏差 | UTC 日界导致生效/失效时刻偏移 8 小时（UTC+8） | 已确认接受；如需本地日界另立需求 |
| product_code 缺失 | 存量证书无该列值，回填时无法确定 product | 回填前需为存量证书补 `product_code`；缺失的证书在回填报告中列出，不静默跳过 |
| 消费方版本差异 | `PRODUCT` 常量若在未来版本变更，本映射随之失效 | 代码中以具名常量集中定义，变更点单一 |
