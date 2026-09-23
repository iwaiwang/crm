"""许可证签发服务 — 固定 RSA 密钥签名、密钥校验和加解密。"""
import base64
import json
import os
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.backends import default_backend
from cryptography.exceptions import InvalidSignature


_ENCRYPTION_KEY = None

_KEY_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "data",
    "cert_encryption.key",
)


def _get_encryption_key() -> bytes:
    """获取或生成 AES 加密密钥。优先从环境变量读取，否则从本地文件读取，否则生成并持久化。"""
    global _ENCRYPTION_KEY
    if _ENCRYPTION_KEY is not None:
        return _ENCRYPTION_KEY
    env_key = os.environ.get("CERT_ENCRYPTION_KEY")
    if env_key:
        _ENCRYPTION_KEY = env_key.encode("utf-8")[:32].ljust(32, b"\x00")
        return _ENCRYPTION_KEY
    if os.path.exists(_KEY_FILE):
        with open(_KEY_FILE, "rb") as f:
            _ENCRYPTION_KEY = f.read()
        if len(_ENCRYPTION_KEY) != 32:
            raise ValueError("许可证主加密密钥长度无效")
        return _ENCRYPTION_KEY
    _ENCRYPTION_KEY = os.urandom(32)
    os.makedirs(os.path.dirname(_KEY_FILE), exist_ok=True)
    with open(_KEY_FILE, "wb") as f:
        f.write(_ENCRYPTION_KEY)
    try:
        os.chmod(_KEY_FILE, 0o600)
    except OSError:
        pass
    return _ENCRYPTION_KEY


def set_encryption_key(key_hex: str) -> None:
    """从数据库 settings 加载持久化的加密密钥"""
    global _ENCRYPTION_KEY
    _ENCRYPTION_KEY = bytes.fromhex(key_hex)


def import_signing_key_pair(
    private_key_pem: bytes,
    public_key_pem: bytes,
    password: str | None = None,
) -> dict:
    """校验导入的 RSA 密钥对并返回规范化、加密后的存储内容。"""
    try:
        private_key = serialization.load_pem_private_key(
            private_key_pem,
            password=password.encode("utf-8") if password else None,
            backend=default_backend(),
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("私钥格式或私钥密码不正确") from exc

    try:
        public_key = serialization.load_pem_public_key(public_key_pem, backend=default_backend())
    except (TypeError, ValueError) as exc:
        raise ValueError("公钥格式不正确，请上传 PEM 格式公钥") from exc

    if not isinstance(private_key, rsa.RSAPrivateKey) or not isinstance(public_key, rsa.RSAPublicKey):
        raise ValueError("当前仅支持 RSA 密钥对")
    if private_key.key_size < 2048:
        raise ValueError("RSA 密钥长度不能低于 2048 位")
    if private_key.public_key().public_numbers() != public_key.public_numbers():
        raise ValueError("导入的公钥与私钥不匹配")

    normalized_private = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    normalized_public = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return {
        "public_key_pem": normalized_public.decode("utf-8"),
        "encrypted_private_key": encrypt_signing_private_key(normalized_private),
        "fingerprint": get_public_key_fingerprint(public_key),
        "algorithm": "RS256",
    }


def get_public_key_fingerprint(public_key: rsa.RSAPublicKey) -> str:
    der = public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    digest = hashes.Hash(hashes.SHA256(), backend=default_backend())
    digest.update(der)
    value = digest.finalize().hex().upper()
    return "SHA256:" + ":".join(value[i:i + 2] for i in range(0, len(value), 2))


def encrypt_signing_private_key(private_key_pem: bytes) -> str:
    """使用带认证的 AES-256-GCM 加密固定签发私钥。"""
    nonce = os.urandom(12)
    ciphertext = AESGCM(_get_encryption_key()).encrypt(nonce, private_key_pem, b"certificate-signing-key-v2")
    return "v2:" + base64.b64encode(nonce + ciphertext).decode("ascii")


def decrypt_signing_private_key(encrypted_value: str) -> bytes:
    if not encrypted_value.startswith("v2:"):
        raise ValueError("不支持的签发私钥存储格式")
    raw = base64.b64decode(encrypted_value[3:], validate=True)
    if len(raw) < 13:
        raise ValueError("签发私钥数据损坏")
    return AESGCM(_get_encryption_key()).decrypt(
        raw[:12], raw[12:], b"certificate-signing-key-v2"
    )


LICENSE_ENVELOPE_VERSION = 3


def _b64url_encode(raw: bytes) -> str:
    """Base64URL 无填充编码，对应 Java 的 Base64.getUrlEncoder().withoutPadding()。"""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_license_field(value: str) -> bytes:
    """解码信封中的 payload/signature；无填充的 Base64URL 需先补齐长度。"""
    padded = value + "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(padded)


def create_license_file(payload: dict, fingerprint: str, encrypted_private_key: str) -> str:
    """对规范化载荷签名，返回可直接下载的 license.lic 内容。"""
    payload_bytes = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    private_key = serialization.load_pem_private_key(
        decrypt_signing_private_key(encrypted_private_key),
        password=None,
        backend=default_backend(),
    )
    signature = private_key.sign(payload_bytes, padding.PKCS1v15(), hashes.SHA256())
    document = {
        "format": "pyxis-license",
        "version": LICENSE_ENVELOPE_VERSION,
        "algorithm": "RS256",
        "key_fingerprint": fingerprint,
        "payload": _b64url_encode(payload_bytes),
        "signature": _b64url_encode(signature),
    }
    return json.dumps(document, ensure_ascii=False, indent=2)


def verify_license_file(license_content: str, public_key_pem: str) -> dict:
    """验证 license.lic 并返回已签名的授权内容，供测试和集成校验使用。"""
    try:
        document = json.loads(license_content)
        if document.get("format") != "pyxis-license" or document.get("version") != LICENSE_ENVELOPE_VERSION:
            raise ValueError("许可证格式不受支持")
        payload_bytes = decode_license_field(document["payload"])
        signature = decode_license_field(document["signature"])
        public_key = serialization.load_pem_public_key(public_key_pem.encode("utf-8"))
        public_key.verify(signature, payload_bytes, padding.PKCS1v15(), hashes.SHA256())
        return json.loads(payload_bytes.decode("utf-8"))
    except InvalidSignature as exc:
        raise ValueError("许可证签名无效") from exc
    except (KeyError, TypeError, json.JSONDecodeError, ValueError) as exc:
        if isinstance(exc, ValueError) and str(exc) in {"许可证格式不受支持", "许可证签名无效"}:
            raise
        raise ValueError("许可证文件格式错误") from exc


def decrypt_private_key(encrypted_pem: str) -> str:
    """解密加密存储的私钥"""
    data = bytes.fromhex(encrypted_pem)
    iv = data[:16]
    ciphertext = data[16:]
    key = _get_encryption_key()
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv), backend=default_backend())
    decryptor = cipher.decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()
    # Remove PKCS7 padding
    pad_len = padded[-1]
    return padded[:-pad_len].decode("utf-8")
