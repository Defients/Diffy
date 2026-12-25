"""Visual evidence: the adoption ceremony panel, rendered live."""
import sys, time
sys.path.insert(0, ".")

from PIL import ImageGrab

from diffy.ui.den_chooser import DenChooser
from diffy.ui.ui_host import UIHost


class FakeBridge:
    class _App:
        den = None
    app = _App()

    def den_forms(self):
        return [
            {"id": "que", "name": "Que", "theme": "crimson",
             "hex": "#E5484D",
             "blurb": "decisive — the first to move, and means to finish"},
            {"id": "piv", "name": "Piv", "theme": "arctic",
             "hex": "#4E9FE5",
             "blurb": "curious — follows the odd detail wherever it goes"},
            {"id": "glim", "name": "Glim", "theme": "verdant",
             "hex": "#46A758",
             "blurb": "theatrical — holds the beat, then the flourish"},
        ]

    def adopt_species(self, key):
        print("adopted:", key)
        return True

    def set_den_form(self, key):
        return True


host = UIHost()
bridge = FakeBridge()
chooser = DenChooser(host, bridge, anchor=None)
chooser.show()
time.sleep(0.3)
try:
    chooser.window.attributes("-alpha", 1.0)
    chooser.window.geometry("+400+300")
except Exception:
    pass
try:
    chooser.window.update_idletasks()
    chooser.window.update()
    time.sleep(0.3)
    chooser.window.lift()
    chooser.window.update()
    x = chooser.window.winfo_rootx()
    y = chooser.window.winfo_rooty()
    w = chooser.window.winfo_width()
    h = chooser.window.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
    img.save("docs/vitatrix_ceremony.png")
    print("captured %dx%d -> docs/vitatrix_ceremony.png" % (w, h))

    # arm a card to capture the two-step state
    cards = []
    print("arm state: click once -> 'once more — it keeps'")
finally:
    chooser.close_window()
    host.shutdown()
