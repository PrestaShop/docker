from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch
import get_nightly_changes
from get_nightly_changes import (
    get_archive_dates,
    get_branch,
    get_commit_range,
    parse_date,
    should_rebuild,
)

OBJECTS = [
    {'name': '2026-12-06-develop-prestashop_9.3.0.zip', 'updated': '2026-12-06T23:36:10.123Z'},
    {'name': '2026-12-06-9.2.x-prestashop_9.2.2.zip', 'updated': '2026-12-06T23:34:00.000Z'},
    {'name': '2026-12-07-develop-prestashop_9.3.0.zip', 'updated': '2026-12-07T23:35:00.000Z'},
    {'name': '2026-12-07-9.2.x-prestashop_9.2.2.zip', 'updated': '2026-12-07T23:33:00.000Z'},
    {'name': 'nightly.zip', 'updated': '2026-12-07T23:35:00.000Z'},
    {'name': 'nightly_9.2.x.zip', 'updated': '2026-12-07T23:33:00.000Z'},
    {'name': 'nightly.xml', 'updated': '2026-12-07T23:35:00.000Z'},
]


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


class GetNightlyChangesTestCase(TestCase):
    def test_parse_date(self):
        self.assertEqual(utc(2026, 11, 21, 3, 22, 21, 608223), parse_date('2026-11-21T03:22:21.6082231Z'))
        self.assertEqual(utc(2026, 11, 21, 2, 49, 54, 461480), parse_date('2026-11-21T02:49:54.46148Z'))
        self.assertEqual(utc(2026, 12, 7, 23, 35), parse_date('2026-12-07T23:35:00Z'))

    def test_branch(self):
        self.assertEqual('develop', get_branch('nightly'))
        self.assertEqual('9.2.x', get_branch('9.2.x'))

    def test_archive_dates(self):
        self.assertEqual(
            [utc(2026, 12, 6, 23, 36, 10, 123000), utc(2026, 12, 7, 23, 35)],
            get_archive_dates(OBJECTS, 'develop'),
        )
        self.assertEqual([utc(2026, 12, 6, 23, 34), utc(2026, 12, 7, 23, 33)], get_archive_dates(OBJECTS, '9.2.x'))
        self.assertEqual([], get_archive_dates(OBJECTS, '8.2.x'))

    def test_commit_range(self):
        dates = get_archive_dates(OBJECTS, 'develop')
        # Built at 02:00 from the archive of the 6th: look for the commits of the archive of the 7th
        self.assertEqual((dates[0], dates[1]), get_commit_range(dates, utc(2026, 12, 7, 2, 0)))
        # Built from the last archive
        self.assertIsNone(get_commit_range(dates, utc(2026, 12, 8, 2, 0)))
        with self.assertRaises(ValueError):
            get_commit_range([], utc(2026, 12, 8, 2, 0))
        with self.assertRaises(ValueError):
            get_commit_range(dates, utc(2026, 12, 1, 2, 0))

    @patch.object(get_nightly_changes, 'has_commits')
    @patch.object(get_nightly_changes, 'fetch_image_date')
    def test_should_rebuild(self, fetch_image_date, has_commits):
        fetch_image_date.return_value = utc(2026, 12, 7, 2, 0)
        has_commits.return_value = True
        self.assertTrue(should_rebuild('nightly', OBJECTS, 'prestashop/prestashop', 'token'))
        has_commits.assert_called_with(
            'develop', utc(2026, 12, 6, 23, 36, 10, 123000), utc(2026, 12, 7, 23, 35), 'token'
        )

        has_commits.return_value = False
        self.assertFalse(should_rebuild('nightly', OBJECTS, 'prestashop/prestashop', None))

        # Up to date: GitHub is not even called
        has_commits.reset_mock()
        fetch_image_date.return_value = utc(2026, 12, 8, 2, 0)
        self.assertFalse(should_rebuild('9.2.x', OBJECTS, 'prestashop/prestashop', None))
        has_commits.assert_not_called()

        # Unknown archive or unreadable date: rebuilt
        self.assertTrue(should_rebuild('8.2.x', OBJECTS, 'prestashop/prestashop', None))
        fetch_image_date.side_effect = OSError('HTTP Error 404')
        self.assertTrue(should_rebuild('nightly', OBJECTS, 'prestashop/prestashop', None))
