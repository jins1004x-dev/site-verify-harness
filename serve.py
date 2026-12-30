# Copyright 2026 The site-verify-harness authors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0

"""WebSocket entry point for the PLE evaluator.

The evaluator starts this file with `serve` from submission.yaml and connects
to 0.0.0.0:$PORT. taskbridge handles the wire protocol (task message, cancel,
done/error); each task session is handed to harness.solve.
"""

import harness
import taskbridge

if __name__ == "__main__":
  taskbridge.run(harness.solve)
