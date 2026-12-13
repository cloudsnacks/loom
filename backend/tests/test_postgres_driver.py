"""Both PostgreSQL drivers are installed, so a URL with or without a driver name works.

SQLAlchemy 2.1 maps a bare ``postgresql://`` URL to psycopg 3; 2.0 mapped it to psycopg2.
"""
import unittest

from sqlalchemy import create_engine


class TestPostgresDrivers(unittest.TestCase):
    def test_each_url_form_loads_its_driver(self) -> None:
        for url in ("postgresql://u:p@db/loom", "postgresql+psycopg://u:p@db/loom", "postgresql+psycopg2://u:p@db/loom"):
            with self.subTest(url=url):
                create_engine(url).dispose()


if __name__ == "__main__":
    unittest.main()
