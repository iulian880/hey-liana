"""Tests for reading what Windows Firewall lets in (offline, on any computer).

Run:  python3 test_firewall.py            (from windows/)
"""

from __future__ import annotations

import contextlib
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import firewall

PYTHON = r"C:\Users\Ion\AppData\Local\Programs\Python\Python313\python.exe"


def rule(action="Allow", profile="Private", app=PYTHON, active="TRUE", way="In", protocol="6"):
    profiles = "".join(f"Profile={name}|" for name in profile.split()) if profile else ""
    return f"v2.32|Action={action}|Active={active}|Dir={way}|Protocol={protocol}|{profiles}App={app}|Name=python.exe|"


class VerdictTests(unittest.TestCase):
    def verdict(self, *rules, network="Private"):
        return firewall.verdict(rules, PYTHON, network)

    def test_what_the_person_answered_is_found(self):
        self.assertIs(self.verdict(rule()), True)
        self.assertIs(self.verdict(rule(app=PYTHON.lower())), True)              # Windows writes it in small letters
        self.assertIs(self.verdict(rule("Block")), False)
        self.assertIsNone(self.verdict())                                        # not asked yet

    def test_a_block_wins(self):
        self.assertIs(self.verdict(rule(), rule("Block")), False)

    def test_only_rules_about_this_network_count(self):
        self.assertIsNone(self.verdict(rule(), network="Public"))
        self.assertIs(self.verdict(rule(), rule("Block", "Public")), True)
        self.assertIs(self.verdict(rule(profile="Private Public"), network="Public"), True)
        self.assertIs(self.verdict(rule(profile=""), network="Public"), True)    # none named: all of them
        self.assertIs(self.verdict(rule(profile="Domain"), network="DomainAuthenticated"), True)

    def test_other_rules_do_not_count(self):
        for other in (rule(app=r"C:\other.exe"), rule(active="FALSE"), rule(way="Out"), rule(protocol="17"), "nonsense"):
            self.assertIsNone(self.verdict(other), other)

    def test_a_rule_for_every_protocol_counts(self):
        self.assertIs(self.verdict(rule().replace("Protocol=6|", "")), True)


class WindowsTests(unittest.TestCase):
    def test_the_rules_are_read_and_nothing_is_written(self):
        class Registry(SimpleNamespace):
            HKEY_LOCAL_MACHINE = 0

            def OpenKey(self, root, path):
                self.path = path
                return contextlib.nullcontext("key")

            def EnumValue(self, key, index):
                if index == 2:
                    raise OSError
                return f"name{index}", f"rule{index}", 1

        with mock.patch.dict(sys.modules, winreg=Registry()):
            self.assertEqual(firewall.rules(), ["rule0", "rule1"])

        class Refusing(Registry):
            def OpenKey(self, root, path):
                raise PermissionError

        with mock.patch.dict(sys.modules, winreg=Refusing()):
            self.assertEqual(firewall.rules(), [])

    def test_the_kind_of_the_network(self):
        asked = []

        def powershell(command, **_):
            asked.append(command)
            return SimpleNamespace(stdout="Public\r\n")

        self.assertEqual(firewall.network("192.168.1.5", run=powershell), "Public")
        self.assertIn("192.168.1.5", asked[0][-1])
        self.assertNotIn("ExecutionPolicy", " ".join(asked[0]))
        self.assertEqual(firewall.network("192.168.1.5", run=lambda *_, **__: SimpleNamespace(stdout="")), "")

        def missing(*_, **__):
            raise FileNotFoundError
        self.assertEqual(firewall.network("192.168.1.5", run=missing), "")


if __name__ == "__main__":
    unittest.main()
