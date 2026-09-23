"""把存量 v2 许可证重签为 v3 格式。

旧格式许可证的 Base64 与载荷键名下游无法解析，重签只改编码，不动任何业务字段。

用法：
    python -m app.scripts.reissue_licenses --dry-run
    python -m app.scripts.reissue_licenses --apply
"""
import argparse
import asyncio
import datetime
import sys

from sqlalchemy import select

from app.database import async_session_maker, init_db
from app.models import Certificate, CertificateSigningKey
from app.services.certificate_service import create_license_file
from app.services.license_claims import build_license_claims

LICENSE_VERSION_TARGET = 3
LICENSE_VERSION_SOURCE = 2


def _as_utc(value: datetime.datetime | None) -> datetime.datetime:
    """把数据库读回的时间规范为带时区的 UTC。

    SQLite 不保存时区，`DateTime(timezone=True)` 读回来的是 naive 值；而库里存的
    一律是 UTC。若直接交给 `astimezone()`，naive 值会按**本地时区**解释（UTC+8 下
    整体偏移 8 小时），签出的 issuedAt 就是错的。故此处显式按 UTC 贴标签。
    """
    if value is None:
        return datetime.datetime.now(datetime.timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


def needs_reissue(cert) -> bool:
    """仅处理 active 的 v2 证书；缺产品代码的留给人工处理，不猜。"""
    return (
        cert.status == "active"
        and cert.license_version == LICENSE_VERSION_SOURCE
        and bool((cert.product_code or "").strip())
    )


async def _run(apply: bool) -> int:
    # 只有真正回填时才允许触碰表结构。init_db() 会经 auto_migrate_columns() 用**裸 sqlite3**
    # 在硬编码路径上执行 ALTER TABLE 并自行 commit，绕过 SQLAlchemy session，因此
    # session.rollback() 撤不掉它 —— 若在 --dry-run 里调用，就会在操作员尚未批准前改写表结构，
    # 与 `--dry-run 只列出，不写库` 的承诺相悖。故 dry-run 完全跳过。
    if apply:
        await init_db()
    async with async_session_maker() as session:
        key = (
            await session.execute(
                select(CertificateSigningKey)
                .where(CertificateSigningKey.is_active == True)
                .order_by(CertificateSigningKey.imported_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if not key:
            print("[ERROR] 未配置签发密钥，无法回填", file=sys.stderr)
            return 1

        certs = (await session.execute(select(Certificate))).scalars().all()
        targets = [c for c in certs if needs_reissue(c)]
        skipped = [
            c for c in certs
            if c.status == "active"
            and c.license_version == LICENSE_VERSION_SOURCE
            and not (c.product_code or "").strip()
        ]

        for c in skipped:
            print(f"[SKIP] {c.cert_serial or c.id} 缺少 product_code，需人工补全后重跑")

        if not targets:
            print(f"[INFO] 无需回填（共 {len(certs)} 张证书）")
            return 0

        for c in targets:
            claims = build_license_claims(c, key, _as_utc(c.issued_at or c.created_at))
            c.license_file = create_license_file(
                claims, key.fingerprint, key.encrypted_private_key
            )
            c.license_version = LICENSE_VERSION_TARGET
            print(f"[{'REISSUE' if apply else 'DRY-RUN'}] {c.cert_serial} {c.customer_name}")

        if apply:
            await session.commit()
            print(f"[DONE] 已重签 {len(targets)} 张证书")
        else:
            await session.rollback()
            print(f"[DONE] 试运行完成，将影响 {len(targets)} 张证书（未写库）")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="重签存量许可证为 v3 格式")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="只列出，不写库")
    group.add_argument("--apply", action="store_true", help="执行重签并写库")
    args = parser.parse_args()
    return asyncio.run(_run(apply=args.apply))


if __name__ == "__main__":
    raise SystemExit(main())
