# 星星镂空柔光分屏

上传一张照片后，上半张用一颗颗五角星镂空拼出与照片相关的连笔英文，星孔露出照片的颜色与纹理，内缘带浅阴影。下半张展示带轻柔光的原照，并在对应位置用暖白星星写出同一个词。默认交付一张 3:4 的 PNG。

![Drift 示例。上半屏用镂空星星拼出连笔字，下半屏在同一个位置用暖白星星呼应。](assets/example.jpg)

## 在支持 Skill 的环境使用

将 `star-diptych-skill` 整个目录放入该环境的 Skills 目录，然后调用 `$star-diptych-skill` 并上传一张原图。可以直接说「用这张图做星星镂空柔光分屏」，也可以指定「单词用 Drift，下屏保留完整构图，柔光淡一点」。

## 手动运行排版脚本

需要 Python 3.9 或更高版本。脚本会寻找本地连笔字体，也可以通过 `--font` 传入本地手写字体文件。以下命令可用随库的原创示例复现同款效果。

```bash
python3 -m pip install -r requirements.txt
python3 scripts/compose.py assets/example-source.png Drift poster.png --photo-fit cover --accent '#497683' --paper-color '#d0e0dc'
```

- `--photo-fit cover` 让下屏铺满，关键内容可能被裁切时使用默认的 `contain`。
- `--focus 0.5 0.3` 指定下屏铺满时的取景重心，坐标分别从左向右、从上向下按 0 到 1 计算。`--letter-focus` 可独立指定星孔的取景。
- `--glow 0.12` 减轻柔光。默认 `0.24`，`0` 关闭滤镜。
- `--accent '#687b83'` 指定主色。省略时自动从源图取样。
- `--paper-color '#ded4b5'` 指定上屏纸面颜色。省略时会沿主色的色相生成较浅的纸色。
- `--texture paper.png` 传入可选浅色纸纹。`--size 960x1280` 指定其他尺寸。

## 文件

- [SKILL.md](SKILL.md) 记录触发条件、执行流程、模型分工和验收规则。
- [示例原图](assets/example-source.png) 可用于手动测试脚本。
- [视觉细则与案例](references/visual-direction.md) 提供选词、取色和构图判断。
- [compose.py](scripts/compose.py) 负责星星连笔排布、上下对位、纸面阴影和原照柔光。

## 许可证

Skill 文档、脚本和随库原创示例均采用 [MIT 许可证](LICENSE)。
