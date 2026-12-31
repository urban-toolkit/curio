"""The network of the neural view field: from a place and a direction to the share of the view that each class fills.

The network of Cobeli and others (IEEE TVCG, 2026, https://doi.org/10.1109/tvcg.2025.3635528) as its code runs it:
``nerf.py`` of urban-toolkit/neural-3d at 612b27bf0bb, lines 60 to 76 and 278.
"""
from __future__ import annotations

import torch
from torch import nn

__all__ = []

#: The network reads the sine and the cosine of 1, 2, 4 ... 512 times each number of a view.
LEVELS = 10
#: The numbers of a view: its place (3), its pitch, its bearing and its roll.
NUMBERS = 6


class ViewField(nn.Module):
    """Ten layers and an outlet. The five low frequencies of a view's numbers go in first, and again half way, and the five
    high ones at the last layer, where the paper's text sends the place in first and the direction last."""

    def __init__(self, classes, width=256):
        super().__init__()
        half = NUMBERS * LEVELS
        self.fc_in = nn.Linear(half, width)
        self.fc_1, self.fc_2, self.fc_3, self.fc_4 = (nn.Linear(width, width) for _ in range(4))
        self.fc_5 = nn.Linear(width + half, width)
        self.fc_6, self.fc_7 = nn.Linear(width, width), nn.Linear(width, width)
        self.fc_8 = nn.Linear(width, width + 1)
        self.fc_9 = nn.Linear(width + half, width // 2)
        self.fc_out = nn.Linear(width // 2, classes)

    @staticmethod
    def waves(numbers):
        """What the network reads of the six numbers of each view."""
        turned = [numbers * 2.0**level for level in range(LEVELS)]
        return torch.cat([wave(t) for t in turned for wave in (torch.sin, torch.cos)], dim=-1)

    def latent(self, waves):
        """The last layer before the outlet: views that look alike lie near each other there."""
        low, high = waves.chunk(2, dim=-1)
        x = torch.relu(self.fc_in(low))
        for layer in (self.fc_1, self.fc_2, self.fc_3, self.fc_4):
            x = torch.relu(layer(x))
        x = torch.relu(self.fc_5(torch.cat([low, x], dim=-1)))
        x = torch.relu(self.fc_7(torch.relu(self.fc_6(x))))
        return torch.relu(self.fc_9(torch.cat([self.fc_8(x)[:, 1:], high], dim=-1)))

    def forward(self, waves):
        """From -1 to 1 for each class: a share is (value + 1) / 2."""
        return torch.tanh(self.fc_out(self.latent(waves)))
