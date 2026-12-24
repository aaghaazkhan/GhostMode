# GhostMode 👻

**Stay ready. Let GhostMode take the front.**

GhostMode is a local privacy shortcut that brings your chosen window forward when your phone detects movement at the door. **All you need is your phone and computer.** No extra sensors, Arduino, or ESP32 required.

**Computer terminal**

<img src="assets/cli.png" width="720" alt="GhostMode welcome screen in the computer terminal">

**Phone browser**

<img src="assets/phone-ui.jpeg" width="280" alt="GhostMode phone page with camera controls and sensitivity set to 10">

## How it works

Pair your phone and computer over the same local network. The phone looks for movement inside the box you draw around the door's moving edge. It processes video on the phone and sends a trigger to your computer. Live frames only go to the computer while the preview is open. GhostMode never records video or uses the cloud.

If GhostMode can't bring your chosen window forward, it tries your fallback. The default is **Desktop**.

## Get started

GhostMode supports **Windows, macOS, and Linux (X11)**. Window switching on macOS and Linux is experimental. macOS may ask for Accessibility and Automation permissions. Linux needs `wmctrl` and `xprop`.

You'll need **Git**, **Python 3.11+**, both devices on the same local network, and a phone browser with camera access. Use Chrome on Android or Safari on iPhone.

Clone the repository, then install and run GhostMode.

```sh
git clone https://github.com/aaghaazkhan/GhostMode.git
cd GhostMode
python -m pip install -e .
ghostmode run
```

1. Use the arrow keys and **Enter** to choose **Set up GhostMode**, then pick your target window and fallback.
2. Scan the terminal QR with your phone. When the page says **Paired**, tap **Test window switch**.
3. Tap **Start camera**, allow camera access, and prop your phone up facing the door. On the computer, choose **Open camera preview**, draw a box along the door's moving edge, and click **Apply detection box**.
4. Choose **Finish setup**. Keep the GhostMode page on screen and your phone unlocked. Tap **Pause camera** whenever you want to stop detection.

**Scan the QR first.** If pairing and the camera both work, you're set. If your browser shows a certificate warning or GhostMode says it needs trusted HTTPS, your phone may need to trust the local certificate. If GhostMode generated it, look for `GhostMode-Phone-CA.cer` in `certs/` next to your config. On Windows, also check `%LOCALAPPDATA%\GhostMode\certs`. [Browser camera requirements](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia#privacy_and_security)

## Dial it in

**Sensitivity 10 is the default and a good starting point.** Try a few slow and quick door movements. If it misses some, raise the slider a little, steady the phone, or aim the box more closely at the moving edge. Steady lighting helps too. If it switches too often, lower the sensitivity or keep passing people and moving shadows out of the box.

> [!NOTE]
> A **false negative** is a missed movement. GhostMode looks for visible changes inside the box, so a slow swing, poor lighting, or a door edge that moves outside the box can still cause a miss. GhostMode is tuned to miss fewer real movements, which means shadows or other motion in the box can sometimes trigger an extra switch. Those extra switches are **false positives**.
