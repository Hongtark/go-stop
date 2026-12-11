"""휴대폰 설치(PWA)용 파일을 만든다. 게임 파일을 고친 뒤 배포 전에 한 번 실행.

python make_pwa.py

- assets/icons/ : 앱 아이콘 (없을 때만 새로 만듦)
- manifest.webmanifest : 앱 이름·아이콘
- sw.js : 모든 게임 파일을 휴대폰에 저장해 두고 인터넷 없이 실행하게 하는 서비스 워커.
          파일 내용이 바뀌면 버전 값이 바뀌어 휴대폰이 새 파일을 받는다.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ICONS = ROOT / "assets" / "icons"


def make_icons():
    from PIL import Image, ImageDraw

    ICONS.mkdir(parents=True, exist_ok=True)
    card = Image.open(ROOT / "assets" / "cards" / "0.png").convert("RGBA")
    for size in (180, 192, 512):
        out = ICONS / f"icon-{size}.png"
        if out.exists():
            continue
        img = Image.new("RGBA", (size, size), (150, 20, 30, 255))
        d = ImageDraw.Draw(img)
        r = size // 10
        d.rounded_rectangle([r // 2, r // 2, size - r // 2, size - r // 2], radius=r, outline=(240, 200, 80, 255), width=max(2, size // 48))
        h = int(size * 0.74)
        w = int(card.width * h / card.height)
        c = card.resize((w, h), Image.LANCZOS)
        img.alpha_composite(c, ((size - w) // 2, (size - h) // 2))
        img.convert("RGB").save(out)


def files():
    out = ["index.html", "manifest.webmanifest"]
    for p in sorted((ROOT / "assets").rglob("*")):
        if p.is_file():
            out.append(p.relative_to(ROOT).as_posix())
    return out


def main():
    make_icons()
    manifest = {
        "name": "용쟁화투 FLOWARS · 맞고",
        "short_name": "용쟁화투",
        "start_url": "./",
        "scope": "./",
        "display": "fullscreen",
        "orientation": "landscape",
        "background_color": "#111111",
        "theme_color": "#111111",
        "icons": [
            {"src": "assets/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "assets/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
        ],
    }
    (ROOT / "manifest.webmanifest").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    lst = files()
    h = hashlib.sha256()
    for f in lst:
        h.update(f.encode())
        h.update((ROOT / f).read_bytes())
    ver = h.hexdigest()[:12]
    sw = f"""// make_pwa.py가 만든 파일. 직접 고치지 말 것.
const VER='gostop-{ver}';
const FILES={json.dumps(["./"] + lst, ensure_ascii=False)};
self.addEventListener('install',e=>{{
  e.waitUntil(caches.open(VER).then(c=>c.addAll(FILES)).then(()=>self.skipWaiting()));
}});
self.addEventListener('activate',e=>{{
  e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==VER).map(k=>caches.delete(k)))).then(()=>self.clients.claim()));
}});
self.addEventListener('fetch',e=>{{
  const u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.origin!==location.origin||u.pathname.includes('/net/'))return;
  e.respondWith(caches.match(e.request,{{ignoreSearch:true}}).then(r=>{{
    if(!r)return fetch(e.request);
    const range=e.request.headers.get('range');
    if(!range)return r;
    // 아이폰 Safari는 소리 파일을 일부(Range)만 달라고 함 → 저장본에서 잘라 206으로 응답
    return r.arrayBuffer().then(buf=>{{
      const m=/bytes=(\\d*)-(\\d*)/.exec(range)||[];const size=buf.byteLength;
      const a=m[1]?+m[1]:0,b=m[2]?Math.min(+m[2],size-1):size-1;
      return new Response(buf.slice(a,b+1),{{status:206,headers:{{'Content-Type':r.headers.get('Content-Type')||'application/octet-stream',
        'Content-Range':`bytes ${{a}}-${{b}}/${{size}}`,'Content-Length':String(b-a+1),'Accept-Ranges':'bytes'}}}});
    }});
  }}));
}});
"""
    (ROOT / "sw.js").write_text(sw, encoding="utf-8")
    total = sum((ROOT / f).stat().st_size for f in lst)
    print(f"sw.js 버전 {ver}, 파일 {len(lst)}개, {total / 1e6:.1f}MB")


if __name__ == "__main__":
    main()
