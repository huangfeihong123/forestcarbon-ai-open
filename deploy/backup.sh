#!/usr/bin/env bash
# 备份持久卷 fc_artifacts（报告 + auth_users.json 含哈希口令 + 存证）到 tar.gz。
# 上 cron 每日跑：  0 3 * * *  /path/to/ForestCarbon_AI/deploy/backup.sh >> /var/log/fc_backup.log 2>&1
# 恢复：  见文末注释。
set -euo pipefail
cd "$(dirname "$0")"

VOL="${FC_VOLUME:-deploy_fc_artifacts}"     # compose 卷名（docker volume ls 可查）
OUT_DIR="${FC_BACKUP_DIR:-$HOME/fc_backups}"
KEEP_DAYS="${FC_BACKUP_KEEP_DAYS:-14}"       # 保留天数
mkdir -p "$OUT_DIR"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT="$OUT_DIR/fc_artifacts_${STAMP}.tar.gz"

echo "▶ 备份卷 $VOL → $OUT"
# 用临时容器挂卷打包（不依赖卷挂载点路径）
docker run --rm -v "${VOL}:/data:ro" -v "${OUT_DIR}:/backup" alpine \
  tar czf "/backup/$(basename "$OUT")" -C /data .

echo "▶ 清理 ${KEEP_DAYS} 天前的旧备份"
find "$OUT_DIR" -name 'fc_artifacts_*.tar.gz' -mtime "+${KEEP_DAYS}" -delete 2>/dev/null || true

echo "✅ 完成：$OUT （$(du -h "$OUT" | cut -f1)）"
echo "   建议再同步到阿里云 OSS：ossutil cp \"$OUT\" oss://your-bucket/fc-backups/"

# 恢复（谨慎，会覆盖现有卷内容）：
#   docker run --rm -v deploy_fc_artifacts:/data -v $HOME/fc_backups:/backup alpine \
#     sh -c 'rm -rf /data/* && tar xzf /backup/fc_artifacts_YYYYMMDD_HHMMSS.tar.gz -C /data'
