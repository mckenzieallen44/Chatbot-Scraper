import argparse
import subprocess
import sys


def run_module(module: str, extra_args: list[str]) -> int:
    """
    Runs a python module like: python -m scraper.ecampus ...
    Returns the exit code.
    """
    cmd = [sys.executable, "-m", module] + extra_args
    print("RUN:", " ".join(cmd), flush=True)
    return subprocess.call(cmd)


def main() -> int:
    parser = argparse.ArgumentParser(description="Nightly scraping entrypoint")
    parser.add_argument(
        "--target",
        required=True,
        choices=["catalog", "ecampus", "geneds"],
        help="Which scraper to run",
    )
    # Optional: allow passing extra args through (if you later add CLI args)
    parser.add_argument("extra", nargs="*", help="Extra args passed to the module")
    args = parser.parse_args()

    if args.target == "catalog":
        return run_module("scraper.catalog", args.extra)

    if args.target == "geneds":
        return run_module("scraper.gened", args.extra)

    if args.target == "ecampus":
        return run_module("scraper.ecampus", args.extra)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())