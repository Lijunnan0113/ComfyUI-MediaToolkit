"""多图串联输入节点（旧 HAIGC_ImageSequence，haigc_psd.py:2332-2408）。

链式累积语义冻结：状态经返回的 NamedImageList/ImageBatchList 携带，
无跨 Queue 自有状态。
"""

import torch
from comfy_api.latest import io

from ...core.psd_layers import PSD_IMAGE_STACK, unwrap_link_input
from ...core.validation import validate_parameters


class NamedImageList(list):
    """IMAGE 列表子类，携带平行 names（旧 2332-2335 一致）。"""

    def __init__(self, items, names=None):
        super().__init__(items)
        self.names = names or []


class ImageBatchList:
    """链值包装对象（旧 2337-2340 一致）。"""

    def __init__(self, images, names=None):
        self.images = images
        self.names = names or []


class ConnectPSDImages(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MediaToolkit_ConnectPSDImages",
            display_name="多图串联输入",
            category="MediaToolkit/PSD",
            description="把多张图像串联为携带图层名的图像序列，供构建PSD图层数据按名分层。每次执行把本节点输入的图像追加到上一层序列尾部；图层名应用到本次追加的全部图像。图像序列输出为逐张 [1,H,W,C] 列表；图层连接输出供下一个多图串联输入继续追加。实际连线语义待用户宿主验证。",
            is_input_list=True,
            inputs=[
                io.Image.Input(
                    "image",
                    display_name="图像",
                    tooltip="本次追加的图像；批量张量按张拆分，3D 张量升为单张。",
                ),
                io.String.Input(
                    "layer_name",
                    display_name="图层名",
                    default="",
                    tooltip="本次追加图像共用的图层名；留空时构建PSD图层数据将使用自动命名。",
                ),
                PSD_IMAGE_STACK.Input(
                    "previous",
                    display_name="上一层",
                    optional=True,
                    tooltip="上一个多图串联输入的图层连接输出；不连接时从空序列开始。",
                ),
            ],
            outputs=[
                io.Image.Output(
                    "sequence",
                    display_name="图像序列",
                    tooltip="累积图像序列（逐张 [1,H,W,C] 列表，携带图层名），供构建PSD图层数据使用。",
                ),
                PSD_IMAGE_STACK.Output(
                    "chain",
                    display_name="图层连接",
                    tooltip="链式累积句柄，供下一个多图串联输入的上一层端口继续追加。",
                ),
            ],
        )

    @classmethod
    def execute(cls, image, layer_name, previous=None):
        # is_input_list 节点：widget/链输入以 list 包装到达；先解包标量再进入 schema 校验。
        layer_name = str(unwrap_link_input(layer_name) or "")
        previous = unwrap_link_input(previous)
        validate_parameters(cls, locals())

        if previous is None:
            current_list = []
            current_names = []
        elif isinstance(previous, ImageBatchList):
            current_list = previous.images
            current_names = getattr(previous, "names", []) or []
        else:
            current_list = []
            current_names = []

        images_in = image
        if not isinstance(images_in, list):
            images_in = [images_in]
        while len(images_in) == 1 and isinstance(images_in[0], list):
            images_in = images_in[0]

        images_to_add = []
        for item in images_in:
            if not isinstance(item, torch.Tensor):
                continue
            if item.dim() == 3:
                item = item.unsqueeze(0)
            if item.dim() != 4:
                continue
            if int(item.shape[0]) > 1:
                for i in range(int(item.shape[0])):
                    images_to_add.append(item[i : i + 1])
            else:
                images_to_add.append(item)

        new_list = list(current_list) + images_to_add
        new_names = current_names + [layer_name for _ in range(len(images_to_add))]

        return io.NodeOutput(NamedImageList(new_list, new_names), ImageBatchList(new_list, new_names))
