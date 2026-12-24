# Only the programs; the script is mounted from the repository, see `backup` in docker/compose.yml.
# The versions of PostgreSQL and MySQL are the same as in compose.yml: an old pg_dump refuses a newer server.
FROM mysql:9.7.4 AS mysql
FROM rclone/rclone:1.75.2 AS rclone

FROM postgres:19.0-trixie
RUN apt-get update \
  && apt-get install -y --no-install-recommends age libncurses6 python3 redis-tools \
  && rm -rf /var/lib/apt/lists/*
COPY --from=mysql /usr/bin/mysql /usr/bin/mysqldump /usr/local/bin/
COPY --from=rclone /usr/local/bin/rclone /usr/local/bin/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LC_ALL=C.UTF-8
ENTRYPOINT ["python3", "/stack/backups/backup.py"]
CMD ["make"]
