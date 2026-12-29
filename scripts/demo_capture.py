"""Capture a captioned demo from the running local app. Requires Playwright and ffmpeg."""
import argparse
import subprocess
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:5173")
    parser.add_argument("--chrome", default="/usr/bin/google-chrome")
    parser.add_argument("--output", default="docs/demo.mp4")
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="repairflow-demo-") as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chrome, headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(args.url)
        page.get_by_text("Tomorrow’s visits and technician workload at a glance.").wait_for()
        page.get_by_text("Asha Verma").first.wait_for()
        slides = []

        def nav(name):
            page.locator("nav").get_by_role("button", name=name, exact=True).click()

        def capture(caption, seconds):
            page.evaluate("""caption => {
              let el = document.getElementById('demo-caption');
              if (!el) {
                el = document.createElement('div'); el.id='demo-caption';
                Object.assign(el.style,{position:'fixed',bottom:'20px',left:'260px',right:'24px',
                  padding:'15px 22px',borderRadius:'12px',background:'#12363b',color:'#fff',
                  fontSize:'20px',fontWeight:'600',lineHeight:'1.4',zIndex:'9999',
                  boxShadow:'0 4px 18px #0003'}); document.body.appendChild(el);
              }
              el.textContent=caption;
            }""", caption)
            page.wait_for_timeout(300)
            filename = Path(tmp) / f"frame-{len(slides):02}.png"
            page.screenshot(path=str(filename))
            slides.append((filename, seconds))

        capture("RepairFlow AI · A text simulation for tomorrow’s appliance repair visits.", 15)
        nav("Call simulator")
        page.get_by_role("button", name="1 Confirm").click()
        page.get_by_text("Existing visit confirmed").wait_for()
        capture("Press 1 to confirm. The calling and detail agents collect the response.", 15)
        nav("Agent workflow")
        page.get_by_text("Structured JSON").wait_for()
        capture("The decision agent validates the result and records a reason.", 15)
        nav("Call simulator")
        page.get_by_role("button", name="2 Cancel").click()
        page.get_by_text("Visit cancelled; freed slot offered to waiting list").wait_for()
        capture("A confirmed cancellation releases the slot inside a database transaction.", 15)
        nav("Technician schedule")
        page.get_by_text("promoted-w1").wait_for()
        capture("The first eligible waiting customer takes the freed slot. The schedule updates live.", 15)
        nav("Call simulator")
        page.get_by_placeholder("Problem: fridge").fill("There is a burning smell from the appliance")
        page.get_by_role("button", name="Send response").click()
        page.get_by_text("Urgent appliance safety concern").wait_for()
        capture("A burning smell triggers an urgent human handoff.", 15)
        nav("Human review")
        page.get_by_text("Urgent appliance safety concern").wait_for()
        capture("A reviewer can inspect the transcript and record a resolution.", 15)
        nav("Call simulator")
        page.get_by_placeholder("Problem: fridge").fill("How much will the repair cost?")
        page.get_by_role("button", name="Send response").click()
        page.get_by_text("No matching FAQ or price evidence").wait_for()
        capture("Unknown prices are escalated. The agent uses only verified FAQ evidence.", 15)
        page.get_by_placeholder("Problem: fridge").fill("What is the inspection fee?")
        page.get_by_role("button", name="Send response").click()
        page.get_by_text("Matched evidence price-inspection").wait_for()
        capture("A known inspection fee is returned with its evidence identifier.", 15)
        nav("Test scenarios")
        page.get_by_role("button", name="Run all 8 cases").click()
        page.get_by_text("Confirm, then not home").wait_for()
        capture("All eight assignment cases run in isolated PostgreSQL schemas.", 15)
        nav("Database evidence")
        page.get_by_text("MongoDB decision document").wait_for()
        page.get_by_text("Loading…").wait_for(state="hidden")
        capture("PostgreSQL owns the schedule. MongoDB stores transcripts and decision evidence.", 15)
        nav("Overview")
        capture("RepairFlow AI · Transactional scheduling, bilingual extraction, and human review.", 15)
        if errors:
            raise RuntimeError(errors)
        browser.close()
        manifest = Path(tmp) / "frames.txt"
        manifest.write_text("".join(f"file '{p}'\nduration {s}\n" for p, s in slides) + f"file '{slides[-1][0]}'\n")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                        "-i", str(manifest), "-vf", "scale=1280:800,fps=24,format=yuv420p",
                        "-t", str(sum(seconds for _, seconds in slides)),
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25",
                        "-movflags", "+faststart", str(output)], check=True)
    print(f"Saved {output}")


if __name__ == "__main__":
    main()
