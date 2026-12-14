<?php
declare(strict_types=1);
/** @var array $_ */
?>
<section class="section">
    <?php if ($_['authorized']): ?>
        <div id="downloader-admin-entitlements" aria-label="<?php p($l->t('Downloader access')); ?>">
            <h2>Downloader</h2>
            <p><?php p($l->t('Loading access settings…')); ?></p>
        </div>
    <?php endif; ?>
</section>
