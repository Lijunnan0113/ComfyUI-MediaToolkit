from .extension import MediaToolkitExtension

WEB_DIRECTORY = "./web"


async def comfy_entrypoint():
    return MediaToolkitExtension()


__all__ = ["comfy_entrypoint", "WEB_DIRECTORY"]
