from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes.auth import router as auth_router
from app.api.routes.boundary_guard import router as boundary_guard_router
from app.api.routes.carbon_eye import router as carbon_eye_router
from app.api.routes.leads import router as leads_router
from app.auth.guard import auth_guard, current_user
from app.core.config import settings
from app.core.database import init_db
from app.services.job_queue import start_worker, stop_worker

app = FastAPI(title=settings.app_name, version=settings.app_version)
# 开发/演示：允许前端仪表盘跨源调用（同源托管于 /platform 时其实不需要，
# 但保留以便直接 file:// 打开或独立托管前端时可用）。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)
# 项目 API 挂鉴权守卫：auth 关（默认）→ 匿名放行（demo/测试不受影响）；
# auth 开（FORESTCARBON_AUTH_ENABLED=true）→ 整个 /projects/* 需有效 JWT。
app.include_router(boundary_guard_router, dependencies=[Depends(auth_guard)])
app.include_router(carbon_eye_router, dependencies=[Depends(auth_guard)])
# 官网预约/联系线索：POST 公开（客户提交），GET 需登录（站主回看）——见 leads.py
app.include_router(leads_router)

_REPO_ROOT = Path(__file__).resolve().parents[2]
# 仪表盘单文件（仓库根），同源托管以便 fetch 相对路径直连后端。
_DASHBOARD_HTML = _REPO_ROOT / "forestcarbon_platform.html"
_REPORTS_DIR = (_REPO_ROOT / "artifacts" / "reports").resolve()
_ASSETS_DIR = (_REPO_ROOT / "assets" / "vendor").resolve()
# 前端构建产物（bun 构建一次 → 由本后端同源托管，运行期纯 conda，无需 bun dev/CORS）。
_WEB_DIST = (_REPO_ROOT / "web" / "dist")
_SAAS_DIST = (_REPO_ROOT / "saas" / "dist")


@app.get("/platform", response_class=HTMLResponse)
def platform() -> HTMLResponse:
    return HTMLResponse(_DASHBOARD_HTML.read_text(encoding="utf-8"))


@app.get("/reports/view/{filename}")
def view_report(filename: str, download: bool = False,
                user: dict = Depends(current_user)):
    """把已生成报告（HTML/PDF）通过 HTTP 交付给前端——DOE 的核心交付物。

    只允许取 artifacts/reports/ 下的文件（basename 化 + 目录约束，防路径穿越）。
    鉴权开启时需有效令牌（Bearer 头或 ?access_token=，因浏览器 window.open 无法设头）。
    download=true 触发浏览器下载，否则内联查看。
    """
    del user  # current_user 已在鉴权开启时强制校验
    fp = (_REPORTS_DIR / Path(filename).name).resolve()
    if not str(fp).startswith(str(_REPORTS_DIR)) or not fp.is_file():
        raise HTTPException(status_code=404, detail="报告不存在")
    suffix = fp.suffix.lower()
    # GeoTIFF（CGCS2000 成果）为二进制成果文件，强制下载
    if suffix in (".tif", ".tiff"):
        return FileResponse(fp, media_type="image/tiff", filename=fp.name)
    # Word 成果（多视角报告 .docx / 降级 .doc）为二进制，强制下载
    if suffix == ".docx":
        return FileResponse(
            fp, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=fp.name)
    if suffix == ".doc":
        return FileResponse(fp, media_type="application/msword", filename=fp.name)
    media = "application/pdf" if suffix == ".pdf" else "text/html"
    return FileResponse(fp, media_type=media,
                        filename=fp.name if download else None)


@app.get("/assets/{filename}")
def vendor_asset(filename: str):
    """本地托管的前端依赖（Chart.js/Leaflet）——离线/内网/等保环境不依赖外部 CDN。"""
    fp = (_ASSETS_DIR / Path(filename).name).resolve()
    if not str(fp).startswith(str(_ASSETS_DIR)) or not fp.is_file():
        raise HTTPException(status_code=404, detail="资源不存在")
    media = {".js": "application/javascript", ".css": "text/css",
             ".png": "image/png"}.get(fp.suffix.lower(), "application/octet-stream")
    return FileResponse(fp, media_type=media)


@app.on_event("startup")
def on_startup() -> None:
    import logging
    log = logging.getLogger("uvicorn.error")
    if settings.auth_enabled and settings.auth_secret == "dev-insecure-change-me":
        log.warning("⚠ 鉴权已开启但仍使用默认 dev 密钥——请设 FORESTCARBON_AUTH_SECRET，否则令牌可被伪造！")
    if settings.auth_enabled and settings.demo_username:
        log.warning("⚠ 生产鉴权已开启且配置了演示账号。公网部署应清空 "
                    "FORESTCARBON_DEMO_USERNAME/FORESTCARBON_DEMO_PASSWORD。")
    init_db()
    start_worker()


@app.on_event("shutdown")
def on_shutdown() -> None:
    stop_worker()


@app.get("/domains/catalog")
def domains_catalog() -> dict:
    """碳汇领域垂直分级目录：七领域按复用档 A/B/C + CCER 方法学状态 + 商业化成熟度 +
    demo 可用性。产品前端"领域垂直目录"卡的单一数据源；A/B 富化 live 方法学画像。"""
    from app.domains import domain_catalog
    return {"domains": domain_catalog()}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": settings.app_version}


@app.get("/")
def root():
    """构建了官网就跳官网，否则返回 API 索引（含前端/工作台入口）。"""
    if (_WEB_DIST / "index.html").is_file():
        return RedirectResponse(url="/site/")
    return {
        "name": settings.app_name,
        "official_site": "/site/  （需先 cd web && bun run build）",
        "workbench": "/app/  （需先 cd saas && bun run build；账号由部署方配置）",
        "legacy_dashboard": "/platform",
        "health": "/health",
    }


# ———— 同源托管 bun 构建产物（放最后，避免遮挡 API 路由）————
# base './' 构建 → 资源相对 ./assets，可在子路径下正常加载。dist 不存在则跳过（不影响测试/未构建环境）。
if (_SAAS_DIST / "index.html").is_file():
    app.mount("/app", StaticFiles(directory=str(_SAAS_DIST), html=True), name="saas")
if (_WEB_DIST / "index.html").is_file():
    app.mount("/site", StaticFiles(directory=str(_WEB_DIST), html=True), name="site")
