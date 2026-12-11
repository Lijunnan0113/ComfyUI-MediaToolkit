from comfy_api.latest import io

from ...core.validation import validate_parameters


class GetImageMaxDimension(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_GetImageMaxDimension",
            display_name="图像最大尺寸",
            category="MediaToolkit/图像",
            description="读取图像首帧的宽度与高度，返回二者较大的像素数，不更改图像或批量。",
            inputs=[io.Image.Input("image", tooltip="图像 [B,H,W,C]，读取首帧宽高。", display_name="图像")],
            outputs=[
                io.Int.Output(
                    id="max_dimension", display_name="最大尺寸", tooltip="首帧宽度与高度中的较大值，整数像素。"
                )
            ],
        )

    @classmethod
    def execute(cls, image):
        validate_parameters(cls, locals())
        # 审查 M10：无形状校验时非规范输入静默返回错误值或抛裸 IndexError。
        if image.ndim != 4 or image.shape[0] < 1:
            raise ValueError("图像须为非空 [B,H,W,C] 张量")
        img = image[0]
        height = img.shape[0]
        width = img.shape[1]
        max_dim = max(width, height)
        max_dim = int(max_dim)
        return io.NodeOutput(max_dim)
