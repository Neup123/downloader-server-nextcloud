<?php
declare(strict_types=1);
// Executed inside the disposable Nextcloud container, using real native services.
// No event publication, user data changes or network/media operations.
require '/var/www/html/lib/base.php';

$factory = \OCP\Server::get(\OCP\L10N\IFactory::class);
$urls = \OCP\Server::get(\OCP\IURLGenerator::class);
$manager = \OCP\Server::get(\OCP\Activity\IManager::class);
$provider = new \OCA\DownloaderBridge\Activity\Provider($urls, $factory);
$expected = [
    'en' => ['Downloads', 'Download', 'Download completed: %s', 'Download failed: %s', 'Download cancelled: %s', 'Download updated: %s'],
    'he' => ['הורדות', 'הורדה', 'ההורדה הושלמה: %s', 'ההורדה נכשלה: %s', 'ההורדה בוטלה: %s', 'ההורדה עודכנה: %s'],
];
function verifyActivity(bool $ok, string $message): void {
    if (!$ok) throw new \RuntimeException($message);
}
foreach ($expected as $language => $labels) {
    $l10n = $factory->get('downloader_bridge', $language);
    $setting = new \OCA\DownloaderBridge\Activity\Setting($l10n);
    verifyActivity($setting->getName() === $labels[0], 'Activity category: ' . $language);
    foreach (['download_completed', 'download_failed', 'download_cancelled', 'download_unknown'] as $i => $subject) {
        foreach ([['title' => 'Fixture %s.mp3'], []] as $params) {
            $event = $manager->generateEvent();
            $event->setApp('downloader_bridge')->setType('downloader_bridge_download')
                ->setSubject($subject, $params)->setObject('download', 'fixture-job');
            $parsed = $provider->parse($language, $event);
            verifyActivity($parsed->getParsedSubject() === sprintf($labels[$i + 2], $params['title'] ?? $labels[1]), 'Activity subject: ' . $language . '/' . $subject);
            verifyActivity($parsed->getSubject() === $subject && $parsed->getSubjectParameters() === $params, 'Original event metadata changed');
            verifyActivity(str_contains($parsed->getLink(), '/apps/downloader_bridge/library?job=fixture-job'), 'Activity link changed');
            verifyActivity($parsed->getIcon() !== '', 'Missing Activity icon');
        }
    }
}
$foreign = $manager->generateEvent();
$foreign->setApp('files')->setType('downloader_bridge_download');
try {
    $provider->parse('he', $foreign);
    throw new \RuntimeException('Foreign event accepted');
} catch (\OCP\Activity\Exceptions\UnknownActivityException) {}
// Publish one disposable-only fixture for the actual Activity feed browser check.
$feedEvent = $manager->generateEvent();
$feedEvent->setApp('downloader_bridge')
    ->setType('downloader_bridge_download')
    ->setAffectedUser('alice')
    ->setAuthor('alice')
    ->setSubject('download_completed', ['title' => 'Activity fixture.mp3'])
    ->setObject('download', 'ci-activity-localization')
    ->setGenerateNotification(false);
$manager->publish($feedEvent);
echo "Real Nextcloud Activity localization: English/Hebrew category, subjects, title fallback, metadata and foreign-event rejection PASS\n";
