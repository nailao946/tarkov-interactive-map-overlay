# -*- coding: utf-8 -*-
"""把预览图顶部状态条放大，便于检查文字与配色。"""
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else src.replace('.png', '_top.png')
    im = Image.open(os.path.join(HERE, '_preview', src)).convert('RGBA')
    top = im.crop((0, 0, im.width, 28))
    top = top.resize((top.width * 3, top.height * 3), Image.NEAREST)
    top.save(os.path.join(HERE, '_preview', os.path.basename(out)))
    print(out)


if __name__ == '__main__':
    main()
