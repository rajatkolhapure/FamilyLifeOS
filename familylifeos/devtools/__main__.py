"""Usage: uv run python -m familylifeos.devtools demo

Starts a throwaway PostgreSQL 15 in Docker, runs the demo and removes the container.
"""

import argparse
import asyncio
import sys

from docker.errors import DockerException
from testcontainers.community.postgres import PostgresContainer

from familylifeos.devtools import demo
from familylifeos.devtools.data_model import SpecError


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m familylifeos.devtools")
    parser.add_argument("command", choices=["demo"], help="demo: build the specified database and look around it")
    parser.parse_args()
    try:
        with PostgresContainer("postgres:15", driver=None) as server:
            asyncio.run(demo.run(server.get_connection_url()))
    except DockerException:
        print("The demo needs Docker, and no running Docker was found. Start it and try again.", file=sys.stderr)
        return 1
    except SpecError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
