#!/usr/bin/env python
"""Filter the nightly versions (read as a JSON list on stdin) down to the ones to rebuild.

A version is rebuilt when the last archive of its branch contains commits that are not in
the published image. The image ships the last archive uploaded before it was pushed, so the
commits to look for are the ones between that archive and the last one. Comparing the
commits with the push date of the image instead would miss a commit pushed between the
upload of an archive (around 23:30 UTC) and the build of the image.

When a date cannot be read, the version is kept: building once too often is better than
shipping an outdated image.
"""

import json
import os
import re
import sys
from datetime import datetime
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

BUCKET_URL = 'https://storage.googleapis.com/storage/v1/b/prestashop-core-nightly/o'
DOCKER_HUB_TAG_URL = 'https://hub.docker.com/v2/repositories/{repository}/tags/{tag}'
GITHUB_COMMITS_URL = 'https://api.github.com/repos/PrestaShop/PrestaShop/commits'


def parse_date(value):
    # Python 3.9 only reads a "+00:00" offset and 3 or 6 digits of fraction
    value = re.sub(r'\.(\d+)', lambda match: '.' + (match.group(1) + '000000')[:6], value.replace('Z', '+00:00'))
    return datetime.fromisoformat(value)


def get_branch(ps_version):
    return 'develop' if ps_version == 'nightly' else ps_version


def get_archive_dates(objects, branch):
    pattern = re.compile(r'^\d{4}-\d{2}-\d{2}-' + re.escape(branch) + r'-prestashop_.+\.zip$')
    return sorted(parse_date(item['updated']) for item in objects if pattern.match(item['name']))


def get_commit_range(archive_dates, image_date):
    """Return the (since, until) dates of the commits to look for, or None if the image is up to date.

    Raise ValueError when the archive of the image cannot be found.
    """
    if not archive_dates:
        raise ValueError('no archive found')
    latest = archive_dates[-1]
    if latest <= image_date:
        return None
    in_image = [date for date in archive_dates if date <= image_date]
    if not in_image:
        raise ValueError('the archive of the image is no longer in the bucket')
    return in_image[-1], latest


def fetch_json(url, headers=None):
    with urlopen(Request(url, headers=headers or {}), timeout=30) as response:
        return json.load(response)


def fetch_bucket_objects():
    objects, token = [], None
    while True:
        params = {'fields': 'items(name,updated),nextPageToken', 'maxResults': 1000}
        if token:
            params['pageToken'] = token
        page = fetch_json(BUCKET_URL + '?' + urlencode(params))
        objects += page.get('items', [])
        token = page.get('nextPageToken')
        if not token:
            return objects


def fetch_image_date(repository, tag):
    url = DOCKER_HUB_TAG_URL.format(repository=repository, tag=quote(tag))
    return parse_date(fetch_json(url)['last_updated'])


def has_commits(branch, since, until, token=None):
    params = {'sha': branch, 'since': since.isoformat(), 'until': until.isoformat(), 'per_page': 1}
    headers = {'Accept': 'application/vnd.github+json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    return len(fetch_json(GITHUB_COMMITS_URL + '?' + urlencode(params), headers)) > 0


def should_rebuild(ps_version, objects, repository, token):
    branch = get_branch(ps_version)
    try:
        commit_range = get_commit_range(get_archive_dates(objects, branch), fetch_image_date(repository, ps_version))
        if commit_range is None:
            log('{}: the image already ships the last archive of {}, skipped'.format(ps_version, branch))
            return False
        if not has_commits(branch, commit_range[0], commit_range[1], token):
            log('{}: no commit on {} between {} and {}, skipped'.format(ps_version, branch, *commit_range))
            return False
        log('{}: new commits on {} between {} and {}, rebuilt'.format(ps_version, branch, *commit_range))
    except Exception as error:
        log('{}: {}, rebuilt'.format(ps_version, error))
    return True


def log(message):
    print(message, file=sys.stderr)


def main():
    ps_versions = json.load(sys.stdin)
    repository = os.environ.get('DOCKER_REPOSITORY') or 'prestashop/prestashop'
    token = os.environ.get('GITHUB_TOKEN')
    try:
        objects = fetch_bucket_objects()
    except Exception as error:
        log('Cannot list the nightly archives ({}), every version is rebuilt'.format(error))
        objects = []
    print(json.dumps([version for version in ps_versions if should_rebuild(version, objects, repository, token)]))


if __name__ == '__main__':
    main()
