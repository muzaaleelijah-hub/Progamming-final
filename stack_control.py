import subprocess
import sys


def run_compose(args):
    cmd = ["docker", "compose", *args]
    print("Running:", " ".join(cmd))
    result = subprocess.run(cmd, text=True)
    if result.returncode != 0:
        sys.exit(result.returncode)


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "up"
    if action == "up":
        run_compose(["up", "-d"])
    elif action == "down":
        run_compose(["down"])
    elif action == "status":
        run_compose(["ps"])
    else:
        print("Usage: python stack_control.py [up|down|status]")