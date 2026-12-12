<?php
declare(strict_types=1);
// Executed inside the disposable Nextcloud container with real native services.
// It queues native assets only; no job, user, entitlement, WebDAV or network state changes.
require '/var/www/html/lib/base.php';

$factory = \OCP\Server::get(\OCP\L10N\IFactory::class);
$appConfig = \OCP\Server::get(\OCP\IAppConfig::class);
$groups = \OCP\Server::get(\OCP\IGroupManager::class);
$session = \OCP\Server::get(\OCP\IUserSession::class);
$containerWidget = \OCP\Server::get(\OCA\DownloaderBridge\Dashboard\DownloadsWidget::class);
if ($containerWidget->getTitle() === '') {
    throw new \RuntimeException('Container-injected Dashboard title is empty');
}

foreach (['en' => 'My downloads', 'he' => 'ההורדות שלי'] as $language => $expected) {
    $widget = new \OCA\DownloaderBridge\Dashboard\DownloadsWidget(
        $appConfig,
        $groups,
        $session,
        $factory->get('downloader_bridge', $language),
    );
    if ($widget->getTitle() !== $expected) {
        throw new \RuntimeException('Dashboard title mismatch: ' . $language);
    }
    if ($widget->getId() !== 'downloader_bridge' || $widget->getOrder() !== 40
        || $widget->getIconClass() !== 'icon-download' || $widget->getUrl() !== null) {
        throw new \RuntimeException('Dashboard native contract changed: ' . $language);
    }
    $widget->load();
}
echo "Real Nextcloud Dashboard localization: container DI, English/Hebrew title, native contract and asset registration PASS\n";
