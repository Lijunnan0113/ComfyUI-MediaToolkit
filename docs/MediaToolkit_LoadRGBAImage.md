# 加载透明通道图像

`MediaToolkit_LoadRGBAImage` · MediaToolkit/输入输出

从ComfyUI input读取单张PNG/WebP/TIFF；含alpha或灰度保留/生成RGBA，无alpha彩色输出RGB。按实际整数位深统一归一化，CPU float32值域[0,1]。MASK保留不透明度alpha：1不透明、0透明，与官方LoadImage的1-alpha极性不同；不会自动取反。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| image | COMBO | — | input目录中的PNG/WebP/TIFF文件，使用原生图片上传控件；文件选项来自当前目录。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | rgba_image | IMAGE | 单张RGBA或RGB图像，所有通道[0,1]。 |
| 1 | mask | MASK | [1,H,W]不透明度alpha；无alpha图像为全1。 |
