"""Entry point for baseline constructors with no original CLI recipe."""
import argparse
import run_one


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dataset')
    p.add_argument('method')
    args = p.parse_args()
    raise SystemExit(run_one.run(args))
