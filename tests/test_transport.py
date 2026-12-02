import unittest

from gi.repository import Gio

from footy_widget.client import LocalClient
from footy_widget.service import INTERFACE, XML


class TransportTests(unittest.TestCase):
    def test_interface_schema_parses(self):
        interface = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
        self.assertEqual(interface.name, INTERFACE)
        self.assertEqual([method.name for method in interface.methods], ["GetSnapshot", "Command"])

    def test_local_subscribers_share_one_state_and_timer(self):
        client = LocalClient(":memory:")
        self.addCleanup(client.close)
        snapshots = []
        client.listeners.extend([lambda s: snapshots.append(s), lambda s: snapshots.append(s)])
        client.command("goal")
        self.assertEqual(len(snapshots), 2)
        self.assertIs(snapshots[0], snapshots[1])
        client.command("set_playing", value=True)
        timer = client.timer
        client.command("card")
        self.assertEqual(client.timer, timer)
        client.command("set_playing", value=False)
        self.assertIsNone(client.timer)

    def test_reset_stops_replay_timer(self):
        client = LocalClient(":memory:")
        self.addCleanup(client.close)
        client.command("set_playing", value=True)
        client.command("reset")
        self.assertIsNone(client.timer)


if __name__ == "__main__":
    unittest.main()
