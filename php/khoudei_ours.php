<?php
// khoudei の当社の公開先（kurage.exbridge.jp）でだけ読む部分。配布 ZIP には入れない（make_zip.py の FILES に無い）。
// 当社への案内（本）と、当社のほかのナビ（kshuro・kghome）へのリンクを、配布版に混ぜないため khoudei.php から分けた（2026-12-29）。

/** 家族向けの電子書籍の枠（2026-12-19）。効果は exdirect の計測で ref=khoudei-<場所>-book を数える。 */
function kh_ours_book_box($where) {
    $u = 'https://www.exdirect.net/mind/houkago-day#ref=khoudei-' . $where . '-book';
    echo '<a href="' . h($u) . '" class="panel" style="display:flex;gap:14px;align-items:center;text-decoration:none;color:inherit;border:2px solid #ecd9a6;background:#fffaf0">'
       . '<img src="https://www.exdirect.net/mind/pub/houkago-day/cover.jpg" alt="電子書籍『放課後等デイサービスの選び方』の表紙" width="72" height="115" loading="lazy" style="width:72px;height:auto;flex:none;border-radius:4px;box-shadow:0 2px 8px rgba(0,0,0,.15)">'
       . '<span style="display:block"><span style="display:block;font-size:12px;font-weight:700;color:#7a5a00">ご家族向けの電子書籍</span>'
       . '<span style="display:block;font-size:17px;font-weight:800;color:var(--ink);margin:2px 0 4px">放課後等デイサービスの選び方</span>'
       . '<span style="display:block;font-size:13.5px;line-height:1.7">児童発達支援との違い、受給者証と障害児支援利用計画の手続き、費用の上限、療育の中身の見方、見学と体験で聞くこと、学校との連携を、こども家庭庁のガイドラインと全国の公表データをもとにまとめました。AI に読ませて、候補の比較や見学の質問づくりにも使えます。</span>'
       . '<span style="display:inline-block;margin-top:6px;font-size:13.5px;font-weight:700;color:var(--teal)">本の中身を見る ▸</span></span></a>';
    // 本の紹介記事（exbridge.jp）と同じシリーズの本（2026-12-21・ref は kurage-khoudei-<行き先>）
    echo '<p class="src" style="margin:-4px 0 14px;font-size:13px;line-height:1.7">当社のブログにも書いています: <a href="https://exbridge.jp/vibeblog/2026-12-19-houkago-day-erabikata-wam-opendata-sekkei.html#ref=kurage-khoudei-exbridge-blog">放課後等デイサービスの選び方｜公表データで探すシステムの設計</a>（exbridge.jp）。同じシリーズの本: <a href="https://www.exdirect.net/mind/grouphome#ref=kurage-khoudei-exdirect-grouphome">『障害者グループホームの選び方』</a></p>';
}

/** 事業所ページの「18歳から先の通い先と住まい」。同じ法人と近くの就労支援（kshuro）・グループホーム（kghome）。
 *  材料は scripts/khoudei_ours.py が作る others 表。表が無ければ出さない。 */
function kh_ours_next_steps($db, $o) {
    global $SELF;
    // 4. 18歳から先の通い先と住まい
    $navis = array('kshuro' => array('label' => '就労支援（卒業後の通い先）', 'path' => '/kshuro.php'),
                   'kghome' => array('label' => 'グループホームなどの住まい', 'path' => '/kghome.php'));
    $corp = array(); $near = array();
    try {
        if ($o['corp_no']) {
            $st = $db->prepare('SELECT * FROM others WHERE corp_no=? ORDER BY (pref=? AND city=?) DESC, (pref=?) DESC, name');
            $st->execute(array($o['corp_no'], $o['pref'], $o['city'], $o['pref']));
            foreach ($st as $r) { $corp[$r['navi']][] = $r; }
        }
        $lat = (float)$o['lat']; $lon = (float)$o['lon']; $km = empty($o['geo_rough']) ? 5 : 0;
        $dlat = $km / 111.0; $dlon = $km / (111.0 * max(cos($lat * M_PI / 180), 0.01));
        $st = $db->prepare('SELECT * FROM others WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?');
        $st->execute(array($lat - $dlat, $lat + $dlat, $lon - $dlon, $lon + $dlon));
        foreach ($st as $r) { if (!empty($r['geo_rough']) || !$km) { continue; } $d = hav($lat, $lon, (float)$r['lat'], (float)$r['lon']); if ($d <= $km) { $r['km'] = $d; $near[$r['navi']][] = $r; } }
        foreach ($near as $k => $v) { usort($v, function ($a, $b) { return $a['km'] < $b['km'] ? -1 : ($a['km'] > $b['km'] ? 1 : 0); }); $near[$k] = array_slice($v, 0, 4); }
    } catch (Exception $e) { $corp = array(); $near = array(); }
    if ($corp || $near) {
        echo '<h2>18歳から先の通い先と住まい</h2>';
        echo '<p class="lead">放課後等デイサービスを使えるのは原則18歳まで（必要なときは20歳まで）です。卒業したあとの通い先（就労支援）と住まい（グループホームなど）を、同じ法人と近くで探せます。</p>';
        if ($corp) {
            $parts = array();
            foreach ($navis as $k => $v) { if (!empty($corp[$k])) { $parts[] = $v['label'] . 'を' . n(count($corp[$k])) . 'か所'; } }
            echo '<div class="panel"><p style="margin:0"><strong>この法人（' . h($o['corp']) . '）は、' . h(implode('、', $parts)) . '運営しています。</strong></p>';
            foreach ($navis as $k => $v) {
                if (empty($corp[$k])) { continue; }
                echo '<h3>' . h($v['label']) . '</h3><ul style="margin:0;padding-left:20px">';
                foreach (array_slice($corp[$k], 0, 6) as $r) {
                    echo '<li><span class="tag b">' . h($r['kind']) . '</span><a href="' . h($v['path'] . '/office/' . $r['oid']) . '">' . h($r['name']) . '</a>（' . h($r['pref'] . $r['city']) . '）</li>';
                }
                echo '</ul>';
                if (count($corp[$k]) > 6) { echo '<p class="src">ほか ' . n(count($corp[$k]) - 6) . 'か所（同じ市区町村・都道府県のものから順に出しています）</p>'; }
            }
            echo '</div>';
        }
        foreach ($navis as $k => $v) {
            if (empty($near[$k])) { continue; }
            echo '<h3>近くの' . h($v['label']) . '</h3><ul style="padding-left:20px">';
            foreach ($near[$k] as $r) {
                echo '<li><span class="tag b">' . h($r['kind']) . '</span><a href="' . h($v['path'] . '/office/' . $r['oid']) . '">' . h($r['name']) . '</a>　' . h(number_format($r['km'], 1)) . ' km（' . h($r['city']) . '）</li>';
            }
            echo '</ul>';
        }
        echo '<p class="src">就労支援は Kurage 就労継続支援ナビ、住まいは Kurage 障害者グループホームナビの、同じ公表データ（WAM NET）からのものです。</p>';
    }
}
