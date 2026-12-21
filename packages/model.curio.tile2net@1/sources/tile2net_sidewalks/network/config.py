"""The settings Tile2Net's network code reads, as its inference leaves them.

Tile2Net keeps its settings in ``tile2net/tileseg/config.py``, which imports
the rest of Tile2Net. This module holds, under the same names, the values the
network's code reads once Tile2Net's ``assert_and_infer_cfg`` has run for its
inference at commit c737a4e, for ``ocrnet.HRNet_Mscale`` with its four
classes: one scale of 1.0 with the network's own 0.5 scale inside it
(``N_SCALES`` None, ``MSCALE_LO_SCALE`` 0.5), batch norm, and no backbone
file, since the trained checkpoint holds every weight. ``fmt_scale`` is
Tile2Net's own, from ``tile2net/tileseg/utils/misc.py`` (NVIDIA's notice,
``LICENSE.tileseg``).
"""

import re

import torch
from torch import nn

#: No function, so a node's header lists none of this module's: only cfg,
#: which the network's modules import.
__all__ = ["cfg"]


class Settings(dict):
    """A dict whose keys also read as attributes, as the network reads them."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as missing:
            raise AttributeError(name) from missing

    __setattr__ = dict.__setitem__


def torch_version_float():
    """torch's major and minor version as a number, as Tile2Net reads it."""
    version = re.search(r'^([0-9]+\.[0-9]+)', torch.__version__)
    return float(version.group(1)) if version else 1.0


def fmt_scale(prefix, scale):
    """
    format scale name

    :prefix: a string that is the beginning of the field name
    :scale: a scale value (0.25, 0.5, 1.0, 2.0)
    """

    scale_str = str(float(scale))
    scale_str.replace('.', '')
    return f'{prefix}_{scale_str}x'


def _stage(modules, branches, block, blocks, channels):
    return Settings(
        NUM_MODULES=modules, NUM_BRANCHES=branches, BLOCK=block,
        NUM_BLOCKS=blocks, NUM_CHANNELS=channels, FUSE_METHOD='SUM',
    )


cfg = Settings(
    EPOCH=0,
    OPTIONS=Settings(TEST_MODE=False, INIT_DECODER=False, TORCH_VERSION=torch_version_float()),
    DATASET=Settings(
        MEAN=[0.485, 0.456, 0.406],
        STD=[0.229, 0.224, 0.225],
        NUM_CLASSES=4,
    ),
    LOSS=Settings(OCR_ALPHA=0.4, OCR_AUX_RMI=False, SUPERVISED_MSCALE_WT=0),
    MODEL=Settings(
        BN='regularnorm',
        BNFUNC=nn.BatchNorm2d,
        MSCALE=True,
        THREE_SCALE=False,
        ALT_TWO_SCALE=False,
        ALIGN_CORNERS=False,
        EXTRA_SCALES='0.5,1.5',
        N_SCALES=None,
        MSCALE_LO_SCALE=0.5,
        OCR_ASPP=False,
        SEGATTN_BOT_CH=256,
        ASPP_BOT_CH=256,
        MSCALE_CAT_SCALE_FLT=False,
        MSCALE_INNER_3x3=True,
        MSCALE_DROPOUT=False,
        MSCALE_OLDARCH=False,
        MSCALE_INIT=0.5,
        ATTNSCALE_BN_HEAD=False,
        GRAD_CKPT=False,
        HRNET_CHECKPOINT=None,
        OCR=Settings(MID_CHANNELS=512, KEY_CHANNELS=256),
        OCR_EXTRA=Settings(
            FINAL_CONV_KERNEL=1,
            STAGE1=Settings(
                NUM_MODULES=1, NUM_RANCHES=1, BLOCK='BOTTLENECK',
                NUM_BLOCKS=[4], NUM_CHANNELS=[64], FUSE_METHOD='SUM',
            ),
            STAGE2=_stage(1, 2, 'BASIC', [4, 4], [48, 96]),
            STAGE3=_stage(4, 3, 'BASIC', [4, 4, 4], [48, 96, 192]),
            STAGE4=_stage(3, 4, 'BASIC', [4, 4, 4, 4], [48, 96, 192, 384]),
        ),
    ),
)
