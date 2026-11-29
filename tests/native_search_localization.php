<?php
declare(strict_types=1);
// Only executed against the disposable fixture, never a production installation.
// Temporarily replace synthetic Alice's metadata index and restore it in finally.
require '/var/www/html/lib/base.php';

use OCA\DownloaderBridge\JobStateContract;
use OCA\DownloaderBridge\Search\DownloadsProvider;
use OCP\Config\IUserConfig;
use OCP\IAppConfig;
use OCP\IGroupManager;
use OCP\IUserManager;
use OCP\IURLGenerator;
use OCP\L10N\IFactory;
use OCP\Server;
use OC\Search\SearchQuery;
use OC\Search\FilterCollection;
use OC\Search\Filter\StringFilter;

function verifySearch(bool $ok, string $message): void {
    if (!$ok) throw new RuntimeException($message);
}
function queryFor(string $term): SearchQuery {
    return new SearchQuery(new FilterCollection(term: new StringFilter($term)), limit: 50);
}
$users = Server::get(IUserManager::class);
$alice = $users->get('alice');
$bob = $users->get('bob');
verifySearch($alice !== null && $bob !== null, 'Missing disposable users');
$config = Server::get(IUserConfig::class);
$app = 'downloader-server-nextcloud';
$key = 'download_search_index';
$before = $config->getValueString('alice', $app, $key, '[]', lazy: true);
$expected = [
    'en' => ['cancelled' => 'Cancelled', 'completed' => 'Completed', 'delivering' => 'Delivering to your destination', 'downloading' => 'Downloading', 'extracting' => 'Extracting', 'failed' => 'Download failed', 'paused' => 'Paused', 'post-processing' => 'Post-processing', 'queued' => 'Queued', 'skipped' => 'Skipped', 'starting' => 'Starting', '' => 'Pending', 'future-state' => 'Unknown status: future-state'],
    'he' => ['cancelled' => 'בוטל', 'completed' => 'הושלמה', 'delivering' => 'מעביר ליעד שנבחר', 'downloading' => 'בהורדה', 'extracting' => 'מחלץ', 'failed' => 'ההורדה נכשלה', 'paused' => 'מושהה', 'post-processing' => 'עיבוד לאחר הורדה', 'queued' => 'ממתין בתור', 'skipped' => 'דולגה', 'starting' => 'מתחיל', '' => 'ממתין', 'future-state' => 'מצב לא ידוע: future-state'],
];
$states = [...JobStateContract::ALL, '', 'future-state'];
$fixture = [];
foreach ($states as $i => $state) {
    $fixture[] = ['id' => 'fixture-' . $i, 'title' => 'locale-fixture-' . $i,
        'status' => $state, 'engine' => 'fixture-engine', 'files' => ['locale-fixture-' . $i . '.mp3']];
}
try {
    verifySearch($config->setValueString('alice', $app, $key, json_encode($fixture, JSON_THROW_ON_ERROR), lazy: true), 'Fixture index write failed');
    foreach ($expected as $language => $labels) {
        $provider = new DownloadsProvider($config, Server::get(IAppConfig::class), Server::get(IGroupManager::class),
            Server::get(IURLGenerator::class), Server::get(IFactory::class)->get('downloader_bridge', $language));
        $result = $provider->search($alice, queryFor('locale-fixture-'))->jsonSerialize();
        verifySearch($result['name'] === ($language === 'he' ? 'הורדות' : 'Downloads'), 'Result group language');
        verifySearch(count($result['entries']) === count($states), 'Missing fixture entries');
        foreach ($states as $i => $state) {
            $entry = $result['entries'][$i]->jsonSerialize();
            verifySearch(isset($labels[$state]), 'Unmapped Core state: ' . $state);
            verifySearch($entry['subline'] === $labels[$state] . ' · fixture-engine · locale-fixture-' . $i . '.mp3', 'Unexpected state label: ' . $language . '/' . $state);
            verifySearch($entry['title'] === 'locale-fixture-' . $i . '.mp3', 'Filename changed');
            verifySearch(str_contains($entry['resourceUrl'], '/apps/downloader_bridge/library?job=fixture-' . $i), 'Link changed');
        }
        foreach (['post-processing', $labels['post-processing']] as $term) {
            $match = $provider->search($alice, queryFor($term))->jsonSerialize()['entries'];
            verifySearch(count($match) === 1 && str_starts_with($match[0]->jsonSerialize()['subline'], $labels['post-processing']), 'Raw/localized search term failed');
        }
        verifySearch($provider->search($bob, queryFor('locale-fixture-'))->jsonSerialize()['entries'] === [], 'Non-entitled user got results');
    }
} finally {
    $config->setValueString('alice', $app, $key, $before, lazy: true);
    verifySearch($config->getValueString('alice', $app, $key, '[]', lazy: true) === $before, 'Fixture restoration failed');
}
echo "Real Nextcloud unified search localization: 26 status cases, raw/localized queries, filenames, links, non-entitled denial and fixture restoration PASS\n";
