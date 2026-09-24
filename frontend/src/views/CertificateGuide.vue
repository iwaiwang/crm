<template>
  <div class="guide-page">
    <div class="page-header"><h2>许可证接入指南</h2></div>

    <el-alert
      title="固定公钥必须编译进程序，不能作为可替换的 public_key.pem 放在 license 目录中。"
      type="warning"
      :closable="false"
      show-icon
      class="section-card"
    />

    <el-card class="section-card">
      <template #header><h3>工作方式</h3></template>
      <el-steps :active="4" align-center>
        <el-step title="导入密钥" description="管理员在 CRM 系统设置导入 RSA 密钥对" />
        <el-step title="内置公钥" description="将下载的公钥内容编译进各产品程序" />
        <el-step title="签发授权" description="CRM 使用固定私钥签发 license.lic" />
        <el-step title="本地验签" description="产品使用内置公钥验证授权内容" />
      </el-steps>
      <p class="description">
        私钥只保存在 CRM 中，不会随许可证下载。公钥可以公开，但必须保护程序中公钥和验证逻辑的完整性。
      </p>
    </el-card>

    <el-card class="section-card">
      <template #header><h3>部署目录</h3></template>
      <p>在证书列表下载已签发的 <code>license.lic</code>，并将其放入产品目录：</p>
      <pre class="code-block">产品安装目录/
├── license/
│   └── license.lic
└── YourApp.exe

程序源码或编译资源中：
└── 固定 RSA 公钥（不要从 license 目录读取）</pre>
    </el-card>

    <el-card class="section-card">
      <template #header><h3>必须执行的验证</h3></template>
      <ol class="validation-list">
        <li>确认文件格式为 <code>pyxis-license</code>，版本为 <code>2</code>，算法为 <code>RS256</code>。</li>
        <li>对 Base64 解码后的原始 <code>payload</code> 字节验证 RSA/SHA-256 签名。</li>
        <li>验签成功后再解析 payload，禁止在验签之前信任其中任何字段。</li>
        <li>检查 <code>not_before</code>、<code>not_after</code>、<code>is_permanent</code>、<code>product_name</code> 和客户信息。</li>
        <li>如启用机器绑定，还应检查签名内容中的机器指纹。</li>
      </ol>
    </el-card>

    <el-card class="section-card">
      <template #header><h3>客户端代码示例</h3></template>
      <el-tabs v-model="activeLang" type="border-card">
        <el-tab-pane label="Python" name="python"><pre class="code-block">{{ pythonExample }}</pre></el-tab-pane>
        <el-tab-pane label="C# (.NET)" name="csharp"><pre class="code-block">{{ csharpExample }}</pre></el-tab-pane>
        <el-tab-pane label="Java" name="java"><pre class="code-block">{{ javaExample }}</pre></el-tab-pane>
      </el-tabs>
    </el-card>

    <el-card class="section-card">
      <template #header><h3>密钥更换注意事项</h3></template>
      <p>更换 CRM 签发密钥后，旧程序内置的公钥无法验证新许可证。正确顺序是：</p>
      <ol class="validation-list">
        <li>准备并测试新密钥对。</li>
        <li>发布内置新公钥的产品版本。</li>
        <li>在 CRM 导入新密钥对。</li>
        <li>为仍在有效期内的客户重新签发许可证。</li>
      </ol>
      <el-alert
        title="离线程序无法实时获知 CRM 中的吊销操作；如需实时吊销，需要增加联网校验或离线吊销列表同步。"
        type="info"
        :closable="false"
        show-icon
      />
    </el-card>
  </div>
</template>

<script setup>
import { ref } from 'vue'

const activeLang = ref('python')

const pythonExample = String.raw`import base64
import datetime
import json
from pathlib import Path
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

# 将 CRM 下载的公钥内容复制到源码常量中，再随程序一起编译。
EMBEDDED_PUBLIC_KEY_PEM = b"""-----BEGIN PUBLIC KEY-----
...在此粘贴公钥...
-----END PUBLIC KEY-----"""

def validate_license(path="license/license.lic", expected_product=None):
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if document.get("format") != "pyxis-license" or document.get("version") != 2:
        raise ValueError("许可证格式不受支持")
    if document.get("algorithm") != "RS256":
        raise ValueError("许可证签名算法不受支持")

    payload_bytes = base64.b64decode(document["payload"], validate=True)
    signature = base64.b64decode(document["signature"], validate=True)
    public_key = serialization.load_pem_public_key(EMBEDDED_PUBLIC_KEY_PEM)
    public_key.verify(signature, payload_bytes, padding.PKCS1v15(), hashes.SHA256())

    license_data = json.loads(payload_bytes.decode("utf-8"))
    today = datetime.date.today()
    if today < datetime.date.fromisoformat(license_data["not_before"]):
        raise ValueError("许可证尚未生效")
    if not license_data.get("is_permanent") and today > datetime.date.fromisoformat(license_data["not_after"]):
        raise ValueError("许可证已过期")
    if expected_product and license_data["product_name"] != expected_product:
        raise ValueError("许可证不属于当前产品")
    return license_data`

const csharpExample = String.raw`using System;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json;

const string EmbeddedPublicKeyPem = @"-----BEGIN PUBLIC KEY-----
...在此粘贴公钥...
-----END PUBLIC KEY-----";

string text = File.ReadAllText("license/license.lic");
using JsonDocument document = JsonDocument.Parse(text);
JsonElement root = document.RootElement;
if (root.GetProperty("format").GetString() != "pyxis-license" ||
    root.GetProperty("version").GetInt32() != 2 ||
    root.GetProperty("algorithm").GetString() != "RS256")
    throw new Exception("许可证格式不受支持");

byte[] payload = Convert.FromBase64String(root.GetProperty("payload").GetString()!);
byte[] signature = Convert.FromBase64String(root.GetProperty("signature").GetString()!);
using RSA rsa = RSA.Create();
rsa.ImportFromPem(EmbeddedPublicKeyPem);
if (!rsa.VerifyData(payload, signature, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1))
    throw new Exception("许可证签名无效");

using JsonDocument license = JsonDocument.Parse(payload);
JsonElement data = license.RootElement;
DateTime notBefore = DateTime.Parse(data.GetProperty("not_before").GetString()!);
bool isPermanent = data.GetProperty("is_permanent").GetBoolean();
DateTime? notAfter = isPermanent ? null : DateTime.Parse(data.GetProperty("not_after").GetString()!);
if (DateTime.Today < notBefore || (!isPermanent && DateTime.Today > notAfter!.Value))
    throw new Exception("许可证不在有效期内");`

const javaExample = String.raw`import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyFactory;
import java.security.Signature;
import java.security.spec.X509EncodedKeySpec;
import java.util.Base64;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

String publicKeyPem = """
-----BEGIN PUBLIC KEY-----
...在此粘贴公钥...
-----END PUBLIC KEY-----
"""; // 作为源码常量编译进程序

ObjectMapper mapper = new ObjectMapper();
JsonNode document = mapper.readTree(Files.readString(Path.of("license/license.lic")));
if (!"pyxis-license".equals(document.get("format").asText()) ||
    document.get("version").asInt() != 2 ||
    !"RS256".equals(document.get("algorithm").asText()))
    throw new SecurityException("许可证格式不受支持");

byte[] payload = Base64.getDecoder().decode(document.get("payload").asText());
byte[] signatureBytes = Base64.getDecoder().decode(document.get("signature").asText());
String body = publicKeyPem.replaceAll("-----[^-]+-----", "").replaceAll("\\s", "");
var publicKey = KeyFactory.getInstance("RSA").generatePublic(
    new X509EncodedKeySpec(Base64.getDecoder().decode(body)));
Signature verifier = Signature.getInstance("SHA256withRSA");
verifier.initVerify(publicKey);
verifier.update(payload);
if (!verifier.verify(signatureBytes))
    throw new SecurityException("许可证签名无效");

JsonNode license = mapper.readTree(new String(payload, StandardCharsets.UTF_8));
// 验签成功后再检查 not_before、is_permanent、not_after、product_name 等业务字段。`
</script>

<style scoped>
.guide-page { padding-bottom: 30px; }
.page-header { margin-bottom: 20px; }
.page-header h2 { margin: 0; }
.section-card { margin-bottom: 20px; }
.description { margin: 24px 0 0; color: #606266; line-height: 1.8; }
.validation-list { color: #606266; line-height: 2; padding-left: 24px; }
.code-block {
  margin: 0;
  padding: 16px;
  overflow-x: auto;
  border-radius: 6px;
  background: #1e1e1e;
  color: #d4d4d4;
  font-family: Consolas, Monaco, monospace;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre;
}
code { padding: 2px 5px; border-radius: 3px; background: #f5f7fa; color: #c7254e; }
h3 { margin: 0; }
</style>
