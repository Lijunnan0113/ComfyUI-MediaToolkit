from .extension import MediaToolkitExtension


async def comfy_entrypoint():
    return MediaToolkitExtension()


__all__ = ["comfy_entrypoint"]
