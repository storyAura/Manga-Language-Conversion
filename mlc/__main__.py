"""让包可以直接运行：python -m mlc ..."""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
