"""Small offline checks executed by smoke.py in the target environment."""

import asyncio
import io
import ssl
from types import SimpleNamespace

HINTS = {
    "DATA_MISSING": "原数据缺失。保持停服，核对清单并单独确认数据恢复范围。",
    "PENDING": "本次未开始，上次可能已切换。保持停服，按上次记录只读诊断，状态不明请联系维护者。",
    "NOT_EMPTY": "首装目录非空，请使用升级入口或另选空目录。",
    "OLD_RECORD": "请使用生成原记录的固定版本维护工具，保留原恢复路径。",
    "RECOVERY_MISSING": "恢复材料或原运行时不完整，请保持停服并联系维护者核对本次备份。",
    "UV_INVALID": "需 uv ≥ 0.12.7，检查锁与 sync 参数或用 -UvPath 指定专用工具。",
    **{
        f"SCHEMA_{tool}_{field}": f"请核对 {tool}.{field}，应为可选、可空的字符串。"
        for tool in ("execute_run", "get_run")
        for field in ("run_id", "thread_id")
    },
    "IMAGE_CODEC_FAILED": "检查 Pillow 的 PNG 和 JPEG 支持。",
    "HTTP_CLIENT_INIT_FAILED": "检查依赖、证书和 Host 的代理设置。",
    "PROXY_INVALID": "请核对代理模式。",
    "PROBE_TIMEOUT": "检查进程占用和验证超时。",
    "PROBE_INVALID": "检查验收工具及目标解释器。",
    "PROTOCOL_FAILED": "核对安装版本、MCP 启动和协议发现。",
    "REGISTRY_WAL_INVALID": "请停服，保留原库和日志，交维护者核对备份。",
    "RECORD_INVALID": "核对本次升级记录、安装路径和原版本。",
    "OLD_ENV_MISSING": "旧环境不可用。请维护者核对备份和原提交，按原锁在新环境安装后复验。",
    "PROJECT_NOT_FOUND": "请修正安装目录。",
    "WORKSPACE_BINDING_MISSING": "请补齐该状态根下遗漏的工作区。",
    "REGISTRY_INVALID": "请保留注册表及伴随文件，核对状态目录和备份。",
    "MAINTENANCE_FAILED": "请检查当前阶段的路径、权限或文件占用。",
}


class Fault(Exception):
    pass


def diagnostic(code, stage="runtime", switched="unknown", backup_verified="unknown"):
    return dict(
        code=code,
        stage=stage,
        switched=switched,
        backup_verified=backup_verified,
        recovery=HINTS[code],
    )


async def client_check(mode: str) -> None:
    from image_replicator.network import create_http_client

    client = create_http_client(SimpleNamespace(proxy_mode=mode, http_timeout=None))
    await client.aclose()


def validate_runtime(mode: str = "environment") -> None:
    """Exercise installed codecs and initialize TLS and HTTP without sending a request."""
    try:
        image_check()
    except Exception as exc:
        raise Fault("IMAGE_CODEC_FAILED") from exc
    try:
        import certifi

        ssl.create_default_context(cafile=certifi.where())
        asyncio.run(client_check(mode))
    except Exception as exc:
        raise Fault("HTTP_CLIENT_INIT_FAILED") from exc


def image_check():
    from PIL import Image

    for fmt in ("PNG", "JPEG"):
        with io.BytesIO() as stream:
            Image.new("RGB", (16, 12), (24, 112, 192)).save(stream, format=fmt)
            stream.seek(0)
            with Image.open(stream) as decoded:
                decoded.load()
                crop = decoded.resize((8, 6)).crop((1, 1, 6, 5))
                if (
                    decoded.format != fmt
                    or decoded.size != (16, 12)
                    or crop.size != (5, 4)
                    or len(crop.tobytes()) != 60
                    or any(
                        abs(a - b) > 5
                        for a, b in zip(crop.getpixel((0, 0)), (24, 112, 192), strict=True)
                    )
                ):
                    raise ValueError("image round trip failed")
