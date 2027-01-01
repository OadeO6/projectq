"""Where the models compute: on the processor, or on a GPU."""

import torch
from projectq_contracts.recognition import Mode


def device_of(mode: Mode) -> torch.device:
    """Raises where there is no GPU and one is wanted: the processor in its place would give other numbers, and be taken
    for a GPU."""
    if mode == "cpu":
        return torch.device("cpu")
    if not torch.cuda.is_available():
        raise RuntimeError("the engine is to run on a GPU, and torch finds none")
    # 32 bits stay 32 bits. Newer cards reckon with fewer by themselves, and then a noisy recording got another caption
    # (engine1-fork docs/ISSUES.md, Round 24).
    torch.backends.cudnn.allow_tf32 = False
    torch.backends.cuda.matmul.allow_tf32 = False
    return torch.device("cuda")
