"""How the network of the neural view field learns: the loop alone, on a graphics card where there is one.

The original takes 8 views a step for 100 passes at a rate of 0.00001. With 256 views a step for 20 passes, at 0.002 falling
to 0, the network learns in a tenth of the time and comes closer to views it never saw. Its last layer starts at the mean of
what is seen. Without that, the first steps on a few thousand views go too far, and every share stays at 0 from then on.
"""
from __future__ import annotations

import contextlib
import math
import os

import torch
from torch import nn

from .network import ViewField

__all__ = []

#: Views a step, the highest rate, and the part of all steps it climbs for.
BATCH, RATE, CLIMB = 256, 0.002, 0.05


def learn(numbers, shares, held_out, passes, seed):
    """The network that learned the *shares* seen in the views of *numbers* that are not *held_out*.

    Returns it, on the CPU and in double precision, with a row for its error on both kinds of views after each pass, and the
    device it learned on. One machine gives the same network each time, to the last bit. Another gives one that is as good
    and not the same, since the smallest difference grows from step to step.
    """
    device = "cuda" if torch.cuda.is_available() else "cpu"
    with _the_same_each_time(seed):
        net = ViewField(shares.shape[1]).double()  # made on the CPU, so that it starts alike on every device
        y, held_out = torch.as_tensor(2 * shares - 1), torch.as_tensor(held_out)
        net.fc_out.bias.data = y[~held_out].mean(0).clamp(-0.999, 0.999).atanh()
        net, y = net.to(device), y.to(device)
        x = net.waves(torch.as_tensor(numbers, device=device))  # the same in every pass
        known, held = (~held_out).nonzero()[:, 0], held_out.nonzero()[:, 0].to(device)
        order, climb = torch.Generator().manual_seed(seed), torch.optim.Adam(net.parameters(), lr=RATE)
        steps = passes * math.ceil(len(known) / BATCH)
        warm = max(1, int(CLIMB * steps))
        rate = torch.optim.lr_scheduler.LambdaLR(climb, lambda n: min(1, (n + 1) / warm) * (0.5 + 0.5 * math.cos(math.pi * min(1, n / steps))))
        loss = []
        for number in range(1, passes + 1):
            total = torch.zeros((), dtype=torch.float64, device=device)
            for some in torch.randperm(len(known), generator=order).split(BATCH):
                rows = known[some].to(device)
                miss = nn.functional.mse_loss(net(x[rows]), y[rows])
                climb.zero_grad()
                miss.backward()
                climb.step()
                rate.step()
                total += miss.detach() * len(rows)
            with torch.no_grad():
                asked = nn.functional.mse_loss(net(x[held]), y[held])
            loss += [{"pass": number, "views": name, "error": math.sqrt(float(value)) / 2}
                     for name, value in (("learned", total / len(known)), ("held out", asked))]
    return net.cpu().requires_grad_(False), loss, device


@contextlib.contextmanager
def _the_same_each_time(seed):
    """Seeded, and with kernels that repeat their numbers alone, while the block runs. Every setting is put back after it."""
    before = os.environ.get("CUBLAS_WORKSPACE_CONFIG")
    strict, warn = torch.are_deterministic_algorithms_enabled(), torch.is_deterministic_algorithms_warn_only_enabled()
    os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
    try:
        with torch.random.fork_rng(devices=range(torch.cuda.device_count())):
            torch.manual_seed(seed)
            torch.use_deterministic_algorithms(True)
            yield
    finally:
        torch.use_deterministic_algorithms(strict, warn_only=warn)
        if before is None:
            os.environ.pop("CUBLAS_WORKSPACE_CONFIG", None)
        else:
            os.environ["CUBLAS_WORKSPACE_CONFIG"] = before
