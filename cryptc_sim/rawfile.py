import numpy as np


def read_raw(path):
    with open(path, "rb") as f:
        data = f.read()
    marker = b"Binary:\n"
    pos = data.find(marker)
    if pos < 0:
        raise ValueError(f"{path}: no binary section")
    header = data[:pos].decode("latin-1").splitlines()
    n_vars = n_points = None
    is_complex = False
    names = []
    in_vars = False
    for line in header:
        if line.startswith("Flags:"):
            is_complex = "complex" in line.lower()
        elif line.startswith("No. Variables:"):
            n_vars = int(line.split(":")[1])
        elif line.startswith("No. Points:"):
            n_points = int(line.split(":")[1])
        elif line.startswith("Variables:"):
            in_vars = True
        elif in_vars:
            parts = line.split()
            if len(parts) >= 3:
                names.append(parts[1].lower())
    if n_vars is None or n_points is None or len(names) != n_vars:
        raise ValueError(f"{path}: malformed header")
    body = data[pos + len(marker):]
    if is_complex:
        values = np.frombuffer(body, dtype="<f8", count=2 * n_vars * n_points)
        values = values[0::2] + 1j * values[1::2]
    else:
        values = np.frombuffer(body, dtype="<f8", count=n_vars * n_points)
    table = values.reshape(n_points, n_vars)
    return {name: table[:, i] for i, name in enumerate(names)}
