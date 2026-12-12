<#
  Копирует проект на виртуальную машину по SSH и запускает нужную часть.
  Пароль от SSH/sudo вводится вручную в консоли — скрипт его не хранит.

  Режим 1 — на ВМ УЖЕ стоят Zabbix, Prometheus и контейнер с PostgreSQL (основной случай):
    .\deploy.ps1 -VmHost 192.168.102.130 -User ubuntu -Existing                         # только скопировать и показать, что есть на ВМ
    .\deploy.ps1 -VmHost 192.168.102.130 -User ubuntu -Existing -DbContainer my-postgres -DbSuperuser metrics   # + схема и данные в ваш контейнер (суперпользователь = POSTGRES_USER из вашего compose)
    .\deploy.ps1 -VmHost 192.168.102.130 -User ubuntu -Existing -Start                   # + запустить сборщик и симулятор
    .\deploy.ps1 -VmHost 192.168.102.130 -User ubuntu -Existing -Start -ZabbixFeeder     # + наполнить ваш Zabbix хостами и значениями

  Режим 2 — чистая ВМ, нужен весь демо-стенд (БД, Prometheus, симулятор, сборщик [, Zabbix]):
    .\deploy.ps1 -VmHost 192.168.102.130 -User ubuntu
    .\deploy.ps1 -VmHost 192.168.102.130 -User ubuntu -WithZabbix

  Если SSH проброшен на другой порт: -Port 2222.
#>
param(
    [Parameter(Mandatory = $true)][string]$VmHost,
    [Parameter(Mandatory = $true)][string]$User,
    [int]$Port = 22,
    [switch]$Existing,
    [string]$DbContainer = "",
    [string]$DbSuperuser = "postgres",
    [switch]$Start,
    [switch]$ZabbixFeeder,
    [switch]$WithZabbix
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$target = "$User@$VmHost"
$remoteDir = "incident-system"

function Invoke-Remote([string]$command, [switch]$Tty) {
    $flags = @("-p", $Port)
    if ($Tty) { $flags += "-t" }
    ssh @flags $target $command
}

Write-Host "==> Копирую файлы на $target ..."
Invoke-Remote "mkdir -p ~/$remoteDir"
foreach ($dir in "db", "collector", "simulator", "vm") {
    scp -P $Port -r "$root\$dir" "${target}:~/$remoteDir/"
}

if ($Existing) {
    if ($DbContainer -ne "") {
        Write-Host "==> Устанавливаю схему и данные в контейнер '$DbContainer' (БД incidents, суперпользователь $DbSuperuser) ..."
        Invoke-Remote "cd ~/$remoteDir/vm && bash apply_db.sh $DbContainer $DbSuperuser" -Tty
    }
    if ($Start) {
        $profile = ""
        if ($ZabbixFeeder) { $profile = "--profile zabbix-feeder" }
        Write-Host "==> Запускаю сборщик и симулятор (понадобится пароль sudo) ..."
        Invoke-Remote "cd ~/$remoteDir/vm && [ -f .env ] || cp .env.existing.example .env; sudo docker compose -f docker-compose.existing.yml $profile up -d --build && sudo docker compose -f docker-compose.existing.yml ps" -Tty
    }
    if ($DbContainer -eq "" -and -not $Start) {
        Write-Host "==> Файлы скопированы. Что уже есть на ВМ:"
        Invoke-Remote "cd ~/$remoteDir/vm && bash discover.sh" -Tty
        Write-Host ""
        Write-Host "Дальше: заполните vm/.env на ВМ (шаблон .env.existing.example), затем запустите этот скрипт ещё раз"
        Write-Host "с -DbContainer <имя контейнера БД>, а потом с -Start. Подробности — в README, раздел 1."
    }
}
else {
    $profile = ""
    if ($WithZabbix) { $profile = "--profile zabbix" }
    Write-Host "==> Запускаю демо-стенд (понадобится пароль sudo) ..."
    Invoke-Remote "cd ~/$remoteDir/vm && [ -f .env ] || cp .env.example .env; sudo docker compose $profile up -d --build && sudo docker compose ps" -Tty
    Write-Host ""
    Write-Host "PgAdmin: http://${VmHost}:5050   Prometheus: http://${VmHost}:9090"
    if ($WithZabbix) { Write-Host "Zabbix: http://${VmHost}:8081  (Admin / zabbix; первый запуск 2-3 минуты)" }
}

Write-Host ""
Write-Host "Адрес БД для клиентского приложения: ${VmHost}:5432   (база incidents)"
