# COVOIT'ALL API

## Lancement

1. Copier `.env.example` vers `.env` et démarrer MongoDB.
2. Installer les dépendances : `pip install -r requirements.txt`.
3. Lancer l'API : `uvicorn app.main:app --reload`.

La documentation interactive est disponible sur `http://localhost:8000/docs`.

Pour créer le premier compte administrateur, exécuter depuis `backend` :

```bash
python scripts/create_admin.py --first-name Admin --last-name COVOITALL --email admin@example.com --phone 00000000 --password "mot-de-passe-securise"
```

## Fonctionnalités Sprint 1

- inscription et authentification JWT ;
- consultation et modification du profil ;
- inscription des chauffeurs avec dépôt local des documents ;
- validation ou refus des dossiers chauffeur par l'administrateur ;
- consultation des chauffeurs approuvés et proposition d'un trajet par un passager.

Les documents chauffeur sont stockés localement dans `backend/uploads/driver-documents`
avec un nom interne aléatoire. Les formats acceptés sont PDF, JPG et PNG, avec une
limite de 8 Mo par fichier.

## Fonctionnalités Sprints 1 à 3 (compléments)

- gestion des arrêts, des lignes (arrêts ordonnés) et des fiches horaires par l'administrateur ;
- véhicules, chauffeurs de navette (avec compte de connexion) et affectations aux lignes, avec contrôle de disponibilité sur la période ;
- trajets de covoiturage publiés par les conducteurs validés (`/api/rides`), recherche multi-critères, réservations (`/api/reservations`) avec acceptation automatique ou manuelle ;
- paiement simulé d'une réservation (`/api/payments/reservations/{id}`, une carte finissant par 0000 est refusée), avis, gains détaillés par trajet ;
- statut du trajet (arrivé au point de rendez-vous, terminé) ;
- signalements typés (incident, litige), clôture par l'administrateur, blocage et déblocage des comptes ;
- service des chauffeurs de navette : feuille de route, partage GPS, embarquement par QR Code signé (5 min), incidents avec mise à jour des temps d'attente ;
- suivi temps réel d'une ligne (`/api/network/lines/{id}/live`) et arrêts à proximité ;
- notifications (approche, retard, annulation, réservation) pour les passagers qui suivent une ligne ;
- statistiques : taux de remplissage des navettes, trajets les plus demandés, réservations par jour.
