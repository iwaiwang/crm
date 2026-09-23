#!/bin/bash
# 用真实 LicenseVerifier 验证一份 license.lic，退出码非 0 即失败。
set -euo pipefail

LICENSE_CORE="${LICENSE_CORE:-$HOME/.superset/worktrees/ofdrw/feat-standalone-server/ofdconvert-license-core}"
LICENSE_FILE="${1:?用法: verify_with_jdk.sh <license.lic> <public_key.pem> [machine_code]}"
PUBLIC_KEY="${2:?用法: verify_with_jdk.sh <license.lic> <public_key.pem> [machine_code]}"
MACHINE_CODE="${3:-UNUSED}"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

CP="$LICENSE_CORE/target/classes"
for j in "$HOME"/.m2/repository/com/fasterxml/jackson/core/jackson-databind/*/jackson-databind-*.jar \
         "$HOME"/.m2/repository/com/fasterxml/jackson/core/jackson-core/*/jackson-core-*.jar \
         "$HOME"/.m2/repository/com/fasterxml/jackson/core/jackson-annotations/*/jackson-annotations-*.jar; do
  [ -e "$j" ] && CP="$CP:$(ls -1 $j | tail -1)"
done

cat > "$WORK/V.java" <<'JAVA'
import com.fasterxml.jackson.databind.ObjectMapper;
import org.ofdrw.license.LicenseVerifier;
import java.nio.file.*;
import java.security.KeyFactory;
import java.security.PublicKey;
import java.security.spec.X509EncodedKeySpec;
import java.time.Instant;
import java.util.Base64;

public class V {
  public static void main(String[] a) throws Exception {
    String machineCode = a.length > 2 ? a[2] : "UNUSED";
    String body = Files.readString(Path.of(a[1]))
        .replaceAll("-----[^-]+-----", "").replaceAll("\\s", "");
    PublicKey key = KeyFactory.getInstance("RSA")
        .generatePublic(new X509EncodedKeySpec(Base64.getDecoder().decode(body)));
    var mapper = new ObjectMapper();
    var snapshot = new LicenseVerifier(mapper)
        .verify(Files.readAllBytes(Path.of(a[0])), key, machineCode, Instant.now());
    // LicenseSnapshot 未覆写 toString()：直接打印只得到对象哈希（LicenseSnapshot@xxxx），
    // 有效与无效快照的输出完全相同，无法作为验收依据。故显式打印 state/message/claims，
    // 并在非 VALID 时以退出码 1 失败——脚本的 `set -e` 会让 CI 真正红掉。
    System.out.println("state   = " + snapshot.getState());
    System.out.println("usable  = " + snapshot.isUsable());
    System.out.println("message = " + snapshot.getMessage());
    System.out.println("claims  = " + (snapshot.getClaims() == null
        ? "null" : mapper.writeValueAsString(snapshot.getClaims())));
    if (!snapshot.isUsable()) {
      System.exit(1);
    }
  }
}
JAVA

java -cp "$CP" "$WORK/V.java" "$LICENSE_FILE" "$PUBLIC_KEY" "$MACHINE_CODE"
