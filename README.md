# Nettoyeur de Disque — v1.2.0

Application Windows (PySide6) pour analyser l'espace disque et nettoyer en toute sécurité :
vue d'ensemble des lecteurs, scan complet en un clic, plus gros fichiers, doublons stricts
(SHA-256), caches temporaires protégés, carte proportionnelle de l'arborescence (treemap),
thème clair/sombre, rapport HTML, nettoyage automatique planifié, licence Pro et mises à jour.

## Lancer (source)

```powershell
cd "C:\Users\Admin\Documents\Open work\disk-cleaner"
.\.venv\Scripts\python main.py
```

Ou double-clique `run.bat` (sans fenêtre console).

## Nouveautés v1.2

- **Scan complet en un clic** depuis la Vue d'ensemble (caches + plus gros fichiers > 200 Mo).
- **Planificateur de nettoyage auto (Pro)** : tâche Windows `NettoyeurDeDisque-AutoClean`
  (quotidien ou hebdomadaire) qui lance `NettoyeurDeDisque.exe --auto-clean` sans interface.
  Journal : `%APPDATA%\NettoyeurDeDisque\auto-clean.log`.
- **Extensions exclues** : liste d'extensions jamais supprimées (`.log, .psd, .db…`).
- **Licence Pro hors-ligne** : clés signées Ed25519 (`NDD1.<payload>.<signature>`), validées
  sans réseau. Générer une clé : `.\.venv\Scripts\python make_license.py client@exemple.fr --name "Client" --exp never`.
  Achat en ligne via Paddle (lien de checkout à brancher dans `SettingsPage._open_checkout`).
- **Mises à jour automatiques (Velopack)** : source `owner/repo` GitHub ou URL HTTP configurable
  dans Paramètres. Nécessite un paquetage Velopack (`vpk`) pour un fonctionnement complet ; un
  build Inno Setup affiche un message d'erreur explicite si la mise à jour est vérifiée.

## Protection des fichiers actifs

Le nettoyage de cache applique quatre verrous avant chaque suppression :

1. **Filtre d'âge** — par défaut, aucun fichier modifié depuis moins de **24 h** n'est touché
   (réglable dans Paramètres, 0 = désactivé).
2. **Mots-clés protégés** — jamais touchés : `opencode`, VS Code, Cursor, JetBrains, Android/Gradle,
   Maven, NuGet, MSBuild, .NET, Go build, Cargo/Rust, Unity, Unreal, node-gyp, npm-, yarn, pnpm,
   Electron, Python/pip, uv, bun, deno, dossiers `tmp-`, WindSurf, Zed, Sublime, Vim, Emacs,
   GitKraken, Sourcetree…
3. **Dossiers protégés personnalisés** — ajoutez vos dossiers de projets dans Paramètres → Dossiers protégés.
4. **Extensions exclues** — ajoutez les extensions à ne jamais supprimer (Paramètres → Protection).

En plus : les fichiers verrouillés par un programme en cours sont ignorés (suppression impossible),
et les suppressions ne visent que les caches (les racines de dossiers ne sont jamais supprimées).

## Onglets

- **Vue d'ensemble** — lecteurs détectés, jauge d'occupation, raccourcis, bouton **Scan complet**.
- **Grands fichiers** — scan d'un dossier, seuil en Mo, corbeille, ouverture de l'emplacement.
- **Doublons** — empreinte rapide 64 Ko → SHA-256 complet, premier exemplaire décoché.
- **Cache & résidus** — 8 catégories, tailles récupérables, compteur de fichiers protégés.
- **Arborescence** — treemap cliquable, double-clic pour descendre.
- **Paramètres** — thème, protection (âge, extensions, dossiers), planificateur, licence Pro, mises à jour.

## Thème et icône

- Thème **clair par défaut**, bascule sombre via le bouton dans la barre latérale ou Paramètres.
  Le choix est mémorisé dans `%APPDATA%\NettoyeurDeDisque\config.json`.
- Badge **PRO** dans la barre latérale quand une licence valide est activée.
- Icône d'application (`assets/icon.ico`, multi-tailles 16→256 px) affichée dans la fenêtre et la barre des tâches.
- Rapport HTML exportable (barre latérale → « Exporter le rapport… »).

## Build exécutable + installateur

```powershell
.\build.ps1
```

Le script enchaîne PyInstaller (one-dir, icône, assets, `python3t.dll` requis par l'extension
Rust de `cryptography`) puis Inno Setup 6 (`ISCC.exe installer.iss`).
Produits : `dist\NettoyeurDeDisque\NettoyeurDeDisque.exe` et
`installer\NettoyeurDeDisque-Setup-1.2.0.exe` (assistant, raccourci Menu Démarrer,
icône Bureau cochée par défaut, désinstalleur).

Diagnostic exécutable : `NettoyeurDeDisque.exe --self-test rapport.txt` (imports, symboles
Velopack, validation de licence) ; nettoyage sans interface : `--auto-clean`.

## Plateformes

- **Windows 10/11 64 bits** — supporté (PySide6/Qt6 exige x64 ; Qt6 ne fournit plus de build 32 bits).
- **Windows 32 bits (x86)** — non supporté par Qt6/Python 64 bits actuels ; il faudrait un build
  Python 32 bits + PySide2/Qt5 (fin de vie), non recommandé.
- Windows 11 ARM : fonctionne via émulation x64 (pas de build ARM natif ici).
