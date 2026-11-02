# 按文件夹索引加载图像

`MediaToolkit_LoadImageByFolderIndex` · MediaToolkit/输入输出

读取任意用户文件夹中的图片，按含数字的自然文件名排序；索引超出数量时使用最后一张。读取单张CPU float32 RGB图像，内部8位解码，忽略alpha。路径空/无效/无图时返回None、0、空文本；解码失败保留数量和文件名。文件内容与列表变化会更新指纹。

以下说明由原生 Schema 生成。

## 输入

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| folder_path | STRING |  | 任意用户图片文件夹，留空不加载；支持PNG/JPG/JPEG/BMP/WEBP/TIFF。 |
| index | INT | 0 | 自然排序索引，从0开始；超过数量选择末张。 |

## 输出

| 槽位 | 端口 | 类型 | 说明 |
|---|---|---|---|
| 0 | image | IMAGE | 单张RGB图像，范围[0,1]；缺图或解码失败为None。 |
| 1 | total | INT | 支持扩展名的图片数量，包括解码失败文件。 |
| 2 | filename | STRING | 所选文件名，无图时为空文本。 |
