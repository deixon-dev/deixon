"""A click command: a shell entry point with no argparse in the tree."""
import click


@click.command()
def cli():
    """Do one thing."""
