"""Keep old detail pages available for byte comparison across a clean build."""
import os
from pathlib import Path
import re
import sys


def link_pages(site, stage):
    source = site / 'rivers'
    if site.is_symlink() or source.is_symlink() or not source.is_dir():
        return
    target = stage / 'rivers'
    target.mkdir()
    with os.scandir(source) as pages:
        for page in pages:
            if (re.fullmatch(r'(?:Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)\.html', page.name)
                    and page.is_file(follow_symlinks=False)):
                try:
                    os.link(page.path, target / page.name, follow_symlinks=False)
                except OSError:
                    # Reuse is optional on filesystems without hard links.
                    return


if __name__ == '__main__':
    link_pages(Path(sys.argv[1]), Path(sys.argv[2]))
