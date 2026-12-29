# Nettoyeur de Disque
<!-- v1.5.0: détails matériels + performances temps réel, pied de page sans virus + crédit SWBS --> — v1.4.0

Application Windows (PySide6) pour analyser l'espace disque et nettoyer en toute sécurité :
vue d'ensemble des lecteurs, scan complet en un clic, plus gros fichiers, doublons stricts
(SHA-256), caches temporaires protégés, carte proportionnelle de l'arborescence (treemap),
thème clair/sombre, rapport HTML et nettoyage automatique planifié.

Toutes les fonctionnalités sont gratuites et débloquées : aucune licence, aucun achat,
aucune vérification de mise à jour dans l'application.

## Lancer (source)

```powershell
cd "C:\Users\Admin\Documents\Open work\disk-cleaner"
.\.venv\Scripts\python main.py
```

Ou double-clique `run.bat` (sans fenêtre console).

## Fonctionnalités

- **Vue d'ensemble** : lecteurs, espace utilisé/libre, scan complet en un clic.
- **Grands fichiers** : fichiers au-dessus d'un seuil de taille, tri, ouverture du dossier.
- **Doublons** : fichiers strictement identiques (taille + SHA-256), un exemplaire décoché par groupe.
- **Cache & résidus** : catégories de caches connues, protections appliquées avant suppression
  (âge minimum, extensions exclues, dossiers protégés, fichiers verrouillés).
- **Arborescence** : treemap proportionnel, navigation par double-clic.
- **Paramètres** : thème (clair par défaut / sombre), protections, dossiers protégés,
  planificateur de nettoyage automatique Windows (`NettoyeurDeDisque-AutoClean`).
- **Rapport HTML** exportable, journal du nettoyage auto : `%APPDATA%\NettoyeurDeDisque\auto-clean.log`.

## Build & release

- `.\build.ps1` : PyInstaller + installateur Inno Setup (`installer\NettoyeurDeDisque-Setup-x.y.z.exe`).
- `.\build.ps1 -SkipInstaller` : PyInstaller seul.
- `.\release.ps1 -NoUpload` : pack Velopack local dans `Releases\`.
- `.\release.ps1` : build, pack et publication GitHub Releases (tag `vX.Y.Z`).
- CI : `.github/workflows/release.yml` publie automatiquement sur tag `v*`.

## CLI

- `--auto-clean` : nettoyage sans interface (utilisé par la tâche planifiée).
- `--self-test <fichier>` : diagnostic d'un build gelé (imports, symboles Velopack, version).
