"""Offline Playwright smoke checks. No HTTP server, NAS or disk access.

Run from project root with python scripts/smoke_ui.py [--channel msedge] [--screens DIR].
All requests go through a local fixture router. Only settings writes to memory are allowed.
"""
import argparse
import math
import json
import time
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from playwright.sync_api import sync_playwright, expect

UI = Path("app/ui").resolve()
ORIGIN = "http://sentinel.invalid"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'self'")
NOW = int(time.time())
SETTINGS = dict(interval=60, retain_days=365, repeat_min=60, avoid_spinup=True,
                notify_recover=True, snapshot_auto_hours=6, snapshot_keep_days=180,
                snapshot_keep_max=500, health_warn=80, health_crit=60,
                temp_warn=dict(hdd=48, ssd=55, nvme=65), temp_crit=dict(hdd=55, ssd=65, nvme=75),
                webhook_url="", pushplus_configured=True, destructive_password_configured=True)
# Only the sanitized SMART counters are needed for the demo.
NVME_SAMPLE = json.loads(Path("tests/fixtures/nvme_ssd.json").read_text(encoding="utf-8"))[
    "nvme_smart_health_information_log"]
DISKS = []
for i, (device, model, size, kind, interface, protocol, temperature, hours, score) in enumerate([
    ("nvme0n1", "WDC PC SN530 SDBPNPZ-256G", 256, "nvme", "NVMe 1.4", "NVME", 34, 359, 99),
    ("sda", "TOSHIBA MG06SCA600E", 6000, "hdd", "SAS 12 Gb/s", "SCSI", 32, 11456, 100),
    ("sdb", "HGST HSH721414AL42M0", 14000, "hdd", "SAS 12 Gb/s", "SCSI", 33, 9102, 100),
    ("sdc", "WDC WD20EFPX-71C4TN0", 2000, "hdd", "SATA 6 Gb/s", "ATA", 40, 8106, 98),
    ("sdd", "Great Wall GW600 256GB", 256, "ssd", "SATA 6 Gb/s", "ATA", 37, 2894, 97),
]):
    DISKS.append(dict(id=f"disk{i}", device="/dev/"+device, model=model, kind=kind, size=size*10**9,
                      serial=f"DEMO-NAS-0{i+1}", interface=interface, protocol=protocol, temperature=temperature,
                      rpm=7200 if kind == "hdd" else None, power_on_hours=hours, health=score, status="ok",
                      health_source="hdsentinel", smart_passed=True, updated_at=NOW-10, firmware="V2.1",
                      nvme=dict(NVME_SAMPLE, percentage_used=1, power_on_hours=hours) if i == 0 else {},
                      scsi={"grown_defect_list": 0} if protocol == "SCSI" else {},
                      attributes=[dict(id=5, name="Reallocated_Sector_Ct", raw=0, value=100)] if protocol == "ATA" else [],
                      raw={"model_name": model, "power_on_hours": hours}))
# Use only the SCSI counters. The 14 TB example reproduces the supplied layout sample.
for index, capacity in [(1, "6tb"), (2, "14tb")]:
    record = json.loads(Path(f"tests/fixtures/sas_{capacity}.json").read_text(encoding="utf-8"))
    DISKS[index]["scsi"] = {name:record["scsi_" + name] for name in (
        "grown_defect_list", "error_counter_log", "start_stop_cycle_counter")}
sample = DISKS[2]["scsi"]
sample["start_stop_cycle_counter"].update(accumulated_start_stop_cycles=29, accumulated_load_unload_cycles=408)
sample["error_counter_log"]["read"].update(errors_corrected_by_eccdelayed=1126,
    total_errors_corrected=1126, correction_algorithm_invocations=10193, gigabytes_processed="27803.501")
sample["error_counter_log"]["write"].update(correction_algorithm_invocations=444, gigabytes_processed="29412.993")
sample["error_counter_log"]["verify"].update(correction_algorithm_invocations=1480)

# Simulated HDD data. No assumptions about vendor-specific counters on a real model.
DISKS[3].update(model="SATA HDD · 2 TB 演示盘", power_cycles=186, form_factor="3.5 inches")
DISKS[3]["attributes"].extend([
    dict(id=174, name="Unexpected_Power_Loss", raw=3, value=100),
    dict(id=192, name="Power-Off_Retract_Count", raw=12, value=100),
])
EVENTS = [
    dict(kind="snapshot", title="已保存自动快照", message="已记录 5 块硬盘的健康指标。"),
    dict(kind="selftest", title="SMART 短自检已完成", message="未发现错误。", disk_id="disk1"),
    dict(kind="fault_recover", title="硬盘状态已恢复正常", message="本次采样未发现异常。", disk_id="disk3"),
    dict(kind="temperature", title="硬盘温度达到预警阈值", message="温度 49 °C，预警阈值 48 °C。", level="warn", disk_id="disk3"),
    dict(kind="fault", title="SMART 检查未通过", message="请检查硬盘。", level="crit", disk_id="disk3",
         notify=True, notify_error="请求超时"),
]
for i, event in enumerate(EVENTS):
    event.update(id=100-i, ts=NOW-[166, 3180, 6120, 7600, 86200][i])
    event.setdefault("level", "info")

class Fixtures:
    def __init__(self):
        self.errors = []
        self.settings = SETTINGS.copy()
        self.writes = []
        self.fail = False
        self.active = True

    def handle(self, route):
        request = route.request
        url = urlsplit(request.url)
        path = url.path
        if url.netloc != "sentinel.invalid" or (request.method != "GET" and path != "/api/settings"):
            self.errors.append("unexpected request "+request.method+" "+path)
            return route.abort()
        if not path.startswith("/api/"):
            file = (UI / (path[1:] or "index.html")).resolve()
            if file.is_relative_to(UI) and file.is_file():
                mime = {".html":"text/html; charset=utf-8",".css":"text/css",".js":"application/javascript",
                        ".png":"image/png", ".svg":"image/svg+xml"}[file.suffix]
                return route.fulfill(body=file.read_bytes(), content_type=mime,
                                     headers={"Content-Security-Policy": CSP})
            self.errors.append("missing asset "+path)
            return route.abort()
        q = parse_qs(url.query)
        disk = q.get("disk", [""])[0]
        if path == "/api/overview":
            data = dict(disks=DISKS, settings=self.settings, monitor={"last_scan": NOW-12},
                        summary=dict(total=len(DISKS), ok=sum(d["status"] == "ok" for d in DISKS),
                                     max_temperature=40, warn=sum(d["status"]=="warn" for d in DISKS)),
                        system=dict(hostname="fnOS-demo", version="1.11.5", data_dir="/demo/hdsentinel"))
        elif path == "/api/events":
            data = {"events":EVENTS}
        elif path == "/api/settings":
            if request.method == "POST":
                if self.fail:
                    return route.fulfill(status=503, json=dict(error="模拟保存失败"))
                self.writes.append(request.post_data_json)
                self.settings.update(request.post_data_json)
            data = dict(settings=self.settings)
        elif path == "/api/snapshots":
            latest = int(time.mktime((2026, 12, 23, 17, 2, 0, 0, 0, -1)))
            def complete(number, changes, auto=0):
                disks = [dict(d, key=d["id"], grade="g", smart_ok=True, pending=0,
                              defects=0, uncorrected=0, rereads=0, reallocated=0, media_errors=0,
                              capacity_h=f"{d['size']/1e9:g} GB") for d in DISKS]
                return dict(id=number, ts=latest-(29-number)*21600, auto=auto, disks=disks, deltas=changes)
            items = [dict(id=29-i, nochange=1, ts=latest-i*21600, disks=[], auto=1) for i in range(10)]
            items.extend([complete(19, {"disk0":["健康度 100 → 99"], "disk3":["健康度 99 → 98"]},1),
                          complete(18, {}), complete(17, {"disk1":["新盘加入（无历史基线）"]},1)])
            if getattr(self,"long_history",False):
                items = [dict(id=80-i, nochange=1, ts=latest+(40-i)*21600, disks=[], auto=1) for i in range(40)] + items
            total = len(items)
            if "all" not in q:
                items = items[:int(q.get("limit", [10])[0])]
            data = dict(items=items, total=total, auto_hours=self.settings["snapshot_auto_hours"],
                        keep_days=180, keep_max=500)
        elif path.startswith("/api/disk/"):
            if path.endswith("/report"):
                data = dict(text="=== START OF INFORMATION SECTION ===\nModel Number: DEMO\n", exit=0)
            else:
                data = dict(disk=next(d for d in DISKS if d["id"] == path.split("/")[-1]))
        elif path.startswith("/api/history/"):
            index = int(path[-1])
            def sample(i):
                temp = DISKS[index]["temperature"] + round(1.5*math.sin(i/(5+index)+index) +
                         math.cos(i/1.8+index) + 0.5*math.sin(i*5) + 2*math.cos(i/13+index))
                return dict(t=NOW-(96-i)*900, temp=temp, health=DISKS[index]["health"])
            data = dict(points=[sample(i) for i in range(97)])
        elif path.endswith("/status"):
            locked = disk == "disk0"
            data = dict(usage=dict(blocked=locked, reasons=["已挂载为系统卷"] if locked else []),
                        destructive_password_configured=True, write_allowed=not locked,
                        geometry=dict(total_sectors=500000000, total_cylinders=31124, total_mb=244140))
            if path == "/api/surface/status" and disk == "disk2":
                data["active"] = dict(mode="read",status="running",start_ts=NOW-800,
                                      bytes_done=4480000000000, bytes_total=14000000000000,
                                      speed_bps=185000000,blocks="1"*3200+"0"*6800,current_block=3200,
                                      start_block=0,end_block=9999,errors=0,bad_blocks=0,repaired=0,max_temp=35)
            if path == "/api/blockread/status" and disk == "disk1" and self.active:
                data["active"] = dict(status="running",total_blocks=5000,blocks_done=1050,
                                      speed_bps=201000000,eta_seconds=82,bins={"lt3":1030,"lt10":20})
            if path == "/api/badsector/status" and disk == "disk1":
                data["latest"] = dict(status="completed",b_ms=480,details=[dict(bad=True,cylinder=654)])
        else:
            self.errors.append("unexpected API "+path)
            return route.abort()
        route.fulfill(json=dict(ok=True, **data))

def run(browser, screens):
    f = Fixtures()
    ctx = browser.new_context(viewport={"width":1440,"height":960}, locale="zh-CN",
                              color_scheme="light", reduced_motion="reduce", service_workers="block")
    ctx.route("**/*", f.handle)
    p = ctx.new_page()
    p.set_default_timeout(4500)
    p.on("pageerror", lambda e: (print("JS", e), f.errors.append(str(e))))
    p.on("console", lambda m: f.errors.append(m.text) if m.type=="error" and "503" not in m.text else None)
    def show(name, width=1440, height=960):
        p.set_viewport_size({"width":width,"height":height})
        p.evaluate("window.scrollTo(0,0)")
        if screens:
            p.mouse.move(0,0)
            p.wait_for_selector('#toast.show', state='hidden',timeout=6000)
            p.screenshot(path=screens/(name+".png"), animations="disabled")
    def check(name):
        assert p.locator(".tab[aria-current=page]").count()==1, name
        for width in (320, 375, 390, 640, 768, 920, 1024, 1280, 1440):
            p.set_viewport_size({"width":width,"height":960})
            size = p.evaluate("document.documentElement.scrollWidth")
            if size > width:
                f.errors.append(f"{name} width {width} overflow {size-width}px")
        print("checked", name, flush=True)
    def nav(key, wait):
        p.click("#nav"+key)
        p.wait_for_selector(wait)
    p.goto(ORIGIN+"/")
    p.wait_for_selector("#recentEvents .event-item")
    assert p.locator(".tab").all_text_contents()==["总览","表面测试","坏道检测","历史快照","事件","设置"]
    expect(p.locator(".disk-card")).to_have_count(5)
    expect(p.locator(".drive-trend svg")).to_have_count(5)
    show("dashboard")
    show("mobile",390,844)
    show("narrow",320,740)
    check("overview")
    p.click("#themeBtn")
    show("dark")
    p.click("#themeBtn")
    p.click('[data-layout="grid"]')
    assert p.locator('#diskGrid').evaluate("el=>getComputedStyle(el).display")=="grid"
    show("cards")
    check("grid")
    p.select_option("#diskFilter","attention")
    expect(p.locator("#diskGrid")).to_contain_text("没有符合")
    p.select_option("#diskFilter","all")
    p.click('[data-layout="list"]')
    p.click('[data-id="disk0"]')
    expect(p.locator("#smartReport")).to_contain_text("Model Number")
    expect(p.locator(".drive-indicators")).to_contain_text("已用寿命")
    p.click('[data-range="168"]')
    expect(p.locator("#historyCsv")).to_have_attribute("href","/api/export.csv?disk=disk0&hours=168")
    show("detail")
    check("NVMe")

    def capture_log(name, width):
        p.set_viewport_size({"width":width, "height":1260})
        if screens:
            p.mouse.move(0,0)
            p.locator("#nvmePanel").evaluate("el=>el.scrollIntoView({block:'start'})")
            p.locator("#nvmePanel").screenshot(path=screens/(name+".png"), animations="disabled")

    expect(p.locator(".nv-stat")).to_have_count(4)
    expect(p.locator(".nv-group")).to_have_count(3)
    expect(p.locator(".nv-line")).to_have_count(12)
    expect(p.locator(".nv-stat.shield")).to_contain_text("0")
    expect(p.locator(".nv-hint").first).to_be_hidden()
    capture_log("nvme",1506)
    capture_log("nvme-mobile",390)
    capture_log("nvme-narrow",320)
    p.click("#themeBtn")
    capture_log("nvme-dark",1506)
    p.click("#themeBtn")
    p.focus("#nvmeHints")
    p.keyboard.press("Enter")
    expect(p.locator(".nv-hint:visible")).to_have_count(16)
    expect(p.locator("#nvmeReadings")).to_contain_text("3,692,195")
    capture_log("nvme-hints",1506)
    check("NVMe explanations")
    full = DISKS[0]["nvme"]
    DISKS[0]["nvme"] = {"percentage_used":1, "available_spare":100, "media_errors":0}
    p.click("#detailRefresh")
    expect(p.locator(".nv-absent")).to_contain_text("11 项未上报")
    assert not p.locator(".nv-absent").evaluate("el=>el.open")
    assert p.locator(".report-guide").evaluate("el=>el.open")
    expect(p.locator("#nvmeHints")).to_have_attribute("aria-expanded", "true")
    p.click("#nvmeHints")
    expect(p.locator(".nv-stat.temperature")).to_contain_text("34")
    expect(p.locator("#nvmeReadings")).not_to_contain_text("--")
    capture_log("nvme-partial",1506)
    p.click(".nv-absent summary")
    expect(p.locator(".nv-absent dt")).to_have_count(11)
    expect(p.locator(".nv-absent dt").first).to_be_visible()
    check("NVMe partial")
    DISKS[0]["nvme"] = dict(full, media_errors=7, critical_warning=2, available_spare=3,
                            temperature=78, percentage_used=105, host_reads=98765432123456)
    DISKS[0]["nvme_error_log"] = {"entries":[{"status_field":"<em>text</em>"}]}
    p.click("#detailRefresh")
    expect(p.locator(".nv-attention")).to_have_count(5)
    expect(p.locator(".nv-source")).to_have_count(1)
    assert not p.locator(".nv-source").evaluate("el=>el.open")
    assert p.locator(".report-guide").evaluate("el=>el.open")
    expect(p.locator(".nv-source em")).to_have_count(0)
    capture_log("nvme-alert",1506)
    capture_log("nvme-alert-mobile",390)
    check("NVMe warning")
    DISKS[0]["nvme"] = {}
    DISKS[0].pop("nvme_error_log")
    p.click("#detailRefresh")
    expect(p.locator("#nvmePanel")).to_contain_text("此设备没有 NVMe 健康日志")
    DISKS[0]["nvme"] = full
    p.click("#detailRefresh")
    expect(p.locator(".nv-stat")).to_have_count(4)
    p.set_viewport_size({"width":1440,"height":960})
    p.focus('[data-st-action="short"]')
    p.keyboard.press("Enter")
    expect(p.locator("#modalCancel")).to_be_focused()
    p.keyboard.press("Shift+Tab")
    expect(p.locator("#modalOk")).to_be_focused()
    p.keyboard.press("Escape")
    expect(p.locator('[data-st-action="short"]')).to_be_focused()
    expect(p.locator("#hddShutdown")).to_have_count(0)
    def go_disk(key):
        nav("Dashboard",".disk-card")
        p.click('[data-id="'+key+'"]')
        p.wait_for_selector("#viewDisk .health-panel")
    def capture_spec(name):
        if screens:
            p.mouse.move(0,0)
            p.locator('.specs-panel').screenshot(path=screens/(name+".png"),animations='disabled')
    go_disk("disk1")
    expect(p.locator("#hddShutdown strong")).to_have_text("未上报")
    check("SAS no shutdown data")
    expect(p.locator(".scsi-matrix:visible")).to_contain_text("567,985.907")
    go_disk("disk2")
    panel=p.locator("#scsiPanel")
    def capture_scsi(name,width):
        p.set_viewport_size({"width":width,"height":1100})
        if screens:
            p.mouse.move(0,0)
            panel.evaluate("el=>el.scrollIntoView({block:'start'})")
            panel.screenshot(path=screens/(name+".png"), animations="disabled")
    expect(panel.locator(".scsi-stat")).to_have_count(4)
    expect(panel.locator(".scsi-matrix:visible tbody tr")).to_have_count(3)
    expect(panel.locator(".scsi-matrix:visible")).to_contain_text("27,803.501")
    expect(panel.locator(".scsi-matrix:visible")).to_contain_text("5.100")
    expect(panel.locator(".scsi-design").last).to_contain_text("600,000")
    capture_scsi("scsi",1606)
    p.click("#themeBtn")
    capture_scsi("scsi-dark",1606)
    p.click("#themeBtn")
    capture_scsi("scsi-tablet",768)
    capture_scsi("scsi-mobile",390)
    capture_scsi("scsi-narrow",320)
    expect(panel.locator(".scsi-matrix:visible tbody tr")).to_have_count(6)
    expect(panel.locator(".scsi-matrix:visible")).to_contain_text("1,126")
    check("SCSI matrix")
    complete=DISKS[2]["scsi"]
    DISKS[2]["scsi"]={"grown_defect_list":4,"error_counter_log":{
        "read":{"total_uncorrected_errors":2, "total_errors_corrected":0},
        "write":{"total_uncorrected_errors":0}}}
    p.click("#detailRefresh")
    expect(panel.locator(".has-count")).to_have_count(2)
    expect(panel.locator(".scsi-write dd")).to_contain_text("0")
    expect(panel.locator(".scsi-verify dd")).to_have_text("—")
    expect(panel.locator(".scsi-cycles")).to_have_count(0)
    check("SCSI partial")
    DISKS[2]["scsi"]={}
    p.click("#detailRefresh")
    expect(panel).to_contain_text("此设备没有可显示的 SCSI 错误计数")
    DISKS[2]["scsi"]=complete
    go_disk("disk3")
    expect(p.locator("#hddShutdown strong")).to_have_text("3 次")
    expect(p.locator("#hddShutdown .shutdown-source")).to_contain_text("SMART 174")
    capture_spec("shutdown")
    p.set_viewport_size({"width":390,"height":900})
    capture_spec("shutdown-mobile")
    check("ATA unexpected loss")
    attrs=DISKS[3]["attributes"]
    attrs[1]["raw"]=0
    p.click("#detailRefresh")
    expect(p.locator("#hddShutdown strong")).to_have_text("0 次")
    attrs.pop(1)
    p.click("#detailRefresh")
    expect(p.locator("#hddShutdown strong")).to_have_text("未上报")
    expect(p.locator(".shutdown-source")).to_contain_text("磁头回缩 12 次")
    capture_spec("shutdown-reference")
    check("ATA retract only")
    go_disk("disk4")
    expect(p.locator("#hddShutdown")).to_have_count(0)
    def verify_picker(key,disk):
        view=p.locator(".view:not(.hidden)")
        expect(view.locator(".surface-disk-tab")).to_have_count(5)
        expect(view.locator(".surface-disk-tab[aria-pressed=true]")).to_have_count(1)
        expect(view.locator(".surface-disk-tab.active")).to_have_attribute("data-"+key+"-disk",disk)
        expect(view.locator(".picker-detail")).to_have_attribute("href","#/disk/"+disk)
        p.wait_for_function("""() => [...document.querySelectorAll('.view:not(.hidden) .picker-art')]
            .every(el=>el.complete && el.naturalWidth > 0)""")
        p.wait_for_function("""() => {
            const r=document.querySelector('.view:not(.hidden) .surface-disk-tab.active').getBoundingClientRect()
            return r.left >= 0 && r.right <= innerWidth
        }""")
    nav("Surface","#surfaceMap")
    verify_picker("surface","disk0")
    p.set_viewport_size({"width":390,"height":844})
    expect(p.locator("#viewSurface .picker-arrows")).to_be_visible()
    p.click('#viewSurface [data-scroll-picker="1"]')
    p.wait_for_function("() => document.querySelector('#viewSurface .surface-disk-picker').scrollLeft>20")
    expect(p.locator("#viewSurface .surface-disk-tab.active")).to_have_attribute("data-surface-disk","disk0")
    p.focus('[data-surface-disk="disk1"]')
    p.keyboard.press('End')
    expect(p.locator('[data-surface-disk="disk4"]')).to_be_focused()
    expect(p.locator('[data-surface-disk="disk0"]')).to_have_attribute("aria-pressed","true")
    p.keyboard.press("Enter")
    p.wait_for_selector("#surfaceMap")
    verify_picker("surface","disk4")
    p.keyboard.press("Home")
    p.keyboard.press("Enter")
    p.wait_for_selector("#surfaceMap")
    verify_picker("surface","disk0")
    p.set_viewport_size({"width":1491,"height":900})
    assert p.locator("#surfaceMode option:disabled").count()==4
    p.click('[data-surface-disk="disk1"]')
    p.wait_for_selector("#surfaceMode option[value=write]:enabled",state="attached")
    verify_picker("surface","disk1")
    expect(p.locator("#viewSurface .picker-arrows")).to_be_hidden()
    show("picker-surface",1491,326)
    show("picker-phone",390,416)
    verify_picker("surface","disk1")
    p.click("#themeBtn")
    show("picker-dark",1491,326)
    p.click("#themeBtn")
    p.set_viewport_size({"width":1440,"height":960})
    p.select_option("#surfaceMode","write")
    p.click("#surfaceStartBtn")
    expect(p.locator("#modalOk")).to_be_disabled()
    expect(p.locator("#modalDestructivePass")).to_be_focused()
    p.fill("#modalDestructivePass","fixture")
    expect(p.locator("#modalOk")).to_be_disabled()
    p.check("#modalDestructiveAck")
    expect(p.locator("#modalOk")).to_be_enabled()
    p.keyboard.press("Escape")
    expect(p.locator("#modalDestructivePass")).to_have_count(0)
    p.click('[data-surface-disk="disk2"]')
    expect(p.locator("#surfacePercent")).to_have_text("32.0%")
    p.focus("#surfaceMap")
    p.keyboard.press("ArrowRight")
    expect(p.locator("#surfaceCellInfo")).to_contain_text("区块: 1 ")
    show("surface")
    show("surface-small",390,844)
    check("surface")
    p.wait_for_function("""() => {
      const selected = document.querySelector('[data-surface-disk].active').getBoundingClientRect()
      return selected.left >= 0 && selected.right <= innerWidth
    }""")
    for view in ("surface", "badsector"):
        p.goto(ORIGIN+"/#/"+view+"/missing-disk")
        expect(p.locator(".view:not(.hidden)")).to_contain_text("目标硬盘不可用")
        assert not p.query_selector(".view:not(.hidden) .surface-controls")
    nav("BadSector","#badStart")
    verify_picker("bad","disk0")
    show("picker-badsector",1508,387)
    show("picker-bad-phone",390,465)
    verify_picker("bad","disk0")
    show("badsector")
    check("cylinder")
    p.click('[data-bad-disk="disk1"]')
    # Wait for the new target: the previous disk also had a disabled repair button.
    verify_picker("bad","disk1")
    expect(p.locator("#badSectorPanel h3")).to_have_text(DISKS[1]["model"])
    p.wait_for_selector("#badRepairBtn")
    expect(p.locator("#badRepairBtn")).to_be_disabled()
    p.fill("#badBMs","860")
    p.wait_for_timeout(1250)
    expect(p.locator("#badBMs")).to_be_focused()
    assert p.input_value("#badBMs")=="860"
    p.click('[data-bad-mode="block"]')
    verify_picker("bad","disk1")
    expect(p.locator("#blockStartBtn")).to_be_disabled()
    show("blockread")
    check("blockread")
    f.active=False
    expect(p.locator("#blockStartBtn")).to_be_enabled()
    nav("Snapshots", ".unchanged")
    expect(p.locator(".snapshot-entry")).to_have_count(10)
    expect(p.locator(".record-normal")).to_have_count(10)
    assert p.locator(".records-table > thead th").all_text_contents() == ["时间","类型","硬盘 / 状态","变化明细"]
    tr = p.locator(".unchanged tr").first.bounding_box()
    assert tr["height"] <= 41, tr
    show("snapshots",1470,900)
    show("snapshot-small",390,844)
    check("unchanged")
    p.click("#themeBtn")
    show("snapshot-dark")
    p.click("#themeBtn")
    p.click("[data-snapshot-more]")
    expect(p.locator(".snapshot-entry")).to_have_count(13)
    p.click("[data-snapshot-more]")
    expect(p.locator(".snapshot-entry")).to_have_count(10)
    p.click('[data-snapshot-filter="changes"]')
    expect(p.locator(".snapshot-entry")).to_have_count(2)
    expect(p.locator("#snapshotsList")).to_contain_text("健康度 100 → 99")
    p.click('[data-snapshot-id="19"]')
    expect(p.locator(".snapshot-detail")).to_have_count(5)
    show("changes")
    show("changes-small",390,844)
    check("snapshot metrics")
    p.click("#snapshotsRefresh")
    expect(p.locator(".snapshot-detail")).to_have_count(5)
    p.click('[data-snapshot-filter="full"]')
    expect(p.locator(".snapshot-entry")).to_have_count(3)
    p.click('[data-snapshot-filter="all"]')
    expect(p.locator(".snapshot-entry")).to_have_count(10)
    f.long_history = True
    p.click("#snapshotsRefresh")
    expect(p.locator("[data-find-full]")).to_have_count(1)
    p.click('[data-snapshot-filter="changes"]')
    expect(p.locator(".snapshot-entry")).to_have_count(2)
    f.long_history = False
    p.click('[data-snapshot-filter="all"]')
    p.click("#snapshotsRefresh")
    expect(p.locator("#snapshotsSummary")).to_contain_text("13")
    p.select_option("#snapshotAutoSelect","12")
    expect(p.locator("#setSnapshotAuto")).to_have_value("12")
    f.fail=True
    p.select_option("#snapshotAutoSelect","24")
    expect(p.locator("#snapshotAutoSelect")).to_have_value("12")
    f.fail=False
    nav("Events","#eventsList .event-item")
    show("events")
    p.select_option("#eventFilter","fault")
    expect(p.locator("#eventsList .event-item")).to_have_count(1)
    expect(p.locator("#eventsList")).to_contain_text("等待重试")
    check("events")
    nav("Settings","#setInterval")
    expect(p.locator("#setInterval")).to_have_value("60")
    expect(p.locator("#setSnapshotAuto")).to_have_value("12")
    show("settings")
    check("settings")
    p.fill("#setInterval", "90")
    p.fill("#setPushToken", "local-placeholder")
    nav("Snapshots", "#snapshotAutoSelect")
    nav("Settings", "#setInterval")
    expect(p.locator("#setInterval")).to_have_value("90")
    expect(p.locator("#setPushToken")).to_have_value("")
    p.select_option("#setSnapshotAuto","0")
    p.click("#saveSettingsBtn")
    expect(p.locator("#snapshotAutoSelect")).to_have_value("0")
    assert len(f.writes)==2 and f.writes[0]=={"snapshot_auto_hours":12}
    assert not {"pushplus_token","destructive_password"}.intersection(f.writes[1])
    nav("Snapshots","#snapshotAutoSelect")
    expect(p.locator("#snapshotsSummary")).to_contain_text("关闭")
    DISKS[3].update(status="warn",warnings=["待映射扇区 1 个"],model="Demo <em>drive</em> "+"A"*80)
    p.goto(ORIGIN+"/#/ssdsentinel")
    expect(p.locator("#alertsBanner")).to_contain_text("关注")
    assert not p.query_selector("#diskGrid em")
    expect(p.locator(".disk-card").first).to_have_attribute("data-status","warn")
    check("warning")
    # Long labels must remain text, with no truncation of identifying data.
    nav("Surface","#surfaceMap")
    p.click('[data-surface-disk="disk3"]')
    verify_picker("surface","disk3")
    expect(p.locator("#surfacePanel h3")).to_have_text(DISKS[3]["model"])
    assert not p.query_selector("#viewSurface .picker-model em")
    # Additional disks beyond the first desktop row can be browsed without
    # changing the selected target, even with long serials and a narrow screen.
    DISKS.extend(dict(DISKS[3],id=f"disk{i}",serial="LONG-"+"A"*28+str(i),
                      model="Test disk "+str(i),device=f"/dev/sd{chr(97+i)}") for i in range(5,9))
    p.goto(ORIGIN+"/#/badsector/disk8")
    p.reload()
    expect(p.locator("#badSectorPanel h3")).to_have_text("Test disk 8")
    expect(p.locator("#viewBadSector .surface-disk-tab")).to_have_count(9)
    expect(p.locator("#viewBadSector .picker-position")).to_have_text("5–9 / 9")
    p.click('#viewBadSector [data-scroll-picker="-1"]')
    expect(p.locator("#viewBadSector .picker-position")).to_have_text("4–8 / 9")
    expect(p.locator("#viewBadSector .surface-disk-tab.active")).to_have_attribute("data-bad-disk","disk8")
    p.set_viewport_size({"width":320,"height":740})
    expect(p.locator("#viewBadSector .picker-position")).to_have_text("9 / 9")
    expect(p.locator("#viewBadSector .surface-disk-tab.active .picker-serial")).to_contain_text(DISKS[8]["serial"])
    assert p.locator("#viewBadSector .surface-disk-tab.active").evaluate("b=>b.scrollWidth<=b.clientWidth")
    DISKS[:] = DISKS[:1]
    p.goto(ORIGIN+"/#/surface/disk0")
    p.reload()
    expect(p.locator("#viewSurface .surface-disk-tab")).to_have_count(1)
    expect(p.locator("#viewSurface .picker-arrows")).to_be_hidden()
    p.goto(ORIGIN+"/#/")
    p.wait_for_selector("#diskGrid .disk-card")
    DISKS.clear()
    p.reload()
    p.wait_for_selector("#emptyState")
    assert not f.errors, f.errors
    print("UI PASS. All requests isolated. Simulated settings saves only.")
    ctx.close()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--channel")
    parser.add_argument("--webkit",action="store_true")
    parser.add_argument("--screens",type=Path)
    args=parser.parse_args()
    if args.screens:
        args.screens.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as pw:
        browser=pw.webkit.launch(headless=True) if args.webkit else pw.chromium.launch(channel=args.channel, headless=True)
        try:
            run(browser,args.screens)
        finally:
            browser.close()
