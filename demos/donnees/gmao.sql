-- GMAO fictive de l'exploitant de trains régionaux, créée pour la formation
-- Architecte IA générative. État au 20 novembre 2026.
--
-- Cohérente avec les documents du corpus (tps/j2-corpus/documents/) :
--   - NS-2026-14 (6 novembre 2026) liste les capteurs du lot 2025-11 sur les rames 4, 9, 12 et 15 ;
--     celui de la rame 9 a été remplacé le 10 novembre (OT-2026-0866) : la note ne le sait pas ;
--   - REX-2026-02 : capteurs des rames 4 et 15 remplacés en octobre 2026 (OT-2026-0790, OT-2026-0802) ;
--   - RI-2026-0871 : OT-2026-0871, rame 12, reporté ;
--   - RI-2026-0874 écrit « rame 27 » : la GMAO rattache OT-2026-0874 à la rame 7, la flotte compte 18 rames.
-- Seuls les capteurs de vitesse CV-2210 (un par essieu, 4 par rame) sont décrits.

DROP SCHEMA IF EXISTS gmao CASCADE;
CREATE SCHEMA gmao;
SET search_path = gmao;

CREATE TABLE rames (
    numero          integer PRIMARY KEY,
    mise_en_service date    NOT NULL,
    etat            text    NOT NULL CHECK (etat IN ('en service', 'immobilisée'))
);

CREATE TABLE lots (
    lot         text PRIMARY KEY,   -- année et mois de fabrication, par exemple 2025-11
    reference   text NOT NULL,      -- la référence de la pièce, par exemple CV-2210
    fabrique_le date NOT NULL
);

CREATE TABLE ordres_travail (
    ordre_travail text    PRIMARY KEY,
    rame          integer NOT NULL REFERENCES rames,
    type          text    NOT NULL,
    ouvert_le     date    NOT NULL,
    clos_le       date,
    statut        text    NOT NULL CHECK (statut IN ('ouvert', 'reporté', 'terminé')),
    motif         text,
    rapport       text    -- la référence du rapport d'intervention dans la GED, s'il y en a un
);

-- Les capteurs posés aujourd'hui : un par essieu. Un capteur déposé disparaît de la table.
CREATE TABLE capteurs_poses (
    numero_serie  text    PRIMARY KEY,
    reference     text    NOT NULL,
    lot           text    NOT NULL REFERENCES lots,
    rame          integer NOT NULL REFERENCES rames,
    essieu        integer NOT NULL CHECK (essieu BETWEEN 1 AND 4),
    pose_le       date    NOT NULL,
    ordre_travail text    REFERENCES ordres_travail,   -- NULL : pose d'origine
    UNIQUE (rame, essieu, reference)
);

INSERT INTO rames (numero, mise_en_service, etat) VALUES
    (1, '2015-02-01', 'en service'),
    (2, '2015-04-01', 'en service'),
    (3, '2015-06-01', 'en service'),
    (4, '2015-08-01', 'en service'),
    (5, '2015-10-01', 'en service'),
    (6, '2015-12-01', 'en service'),
    (7, '2016-02-01', 'en service'),
    (8, '2016-04-01', 'en service'),
    (9, '2016-06-01', 'en service'),
    (10, '2016-08-01', 'en service'),
    (11, '2016-10-01', 'en service'),
    (12, '2016-12-01', 'immobilisée'),
    (13, '2017-02-01', 'en service'),
    (14, '2017-04-01', 'en service'),
    (15, '2017-06-01', 'en service'),
    (16, '2017-08-01', 'en service'),
    (17, '2017-10-01', 'en service'),
    (18, '2017-12-01', 'en service');

INSERT INTO lots (lot, reference, fabrique_le) VALUES
    ('2014-11', 'CV-2210', '2014-11-01'),
    ('2015-10', 'CV-2210', '2015-10-01'),
    ('2016-10', 'CV-2210', '2016-10-01'),
    ('2024-06', 'CV-2210', '2024-06-01'),
    ('2025-11', 'CV-2210', '2025-11-01'),
    ('2026-03', 'CV-2210', '2026-03-01');

INSERT INTO ordres_travail (ordre_travail, rame, type, ouvert_le, clos_le, statut, motif, rapport) VALUES
    ('OT-2024-0611', 2, 'Remplacement du capteur de vitesse', '2024-09-12', '2024-09-12', 'terminé', 'Signal de vitesse erroné sur l''essieu 3', NULL),
    ('OT-2024-0702', 7, 'Visite de niveau 2', '2024-11-05', '2024-11-06', 'terminé', 'Capteur de vitesse de l''essieu 1 remplacé', NULL),
    ('OT-2025-0118', 11, 'Remplacement du capteur de vitesse', '2025-02-18', '2025-02-18', 'terminé', 'Connecteur du capteur de l''essieu 2 endommagé', NULL),
    ('OT-2025-0240', 16, 'Visite de niveau 2', '2025-04-22', '2025-04-23', 'terminé', 'Capteur de vitesse de l''essieu 4 remplacé', NULL),
    ('OT-2025-0533', 9, 'Contrôle après freinages d''urgence', '2025-06-14', '2025-06-16', 'terminé', 'Fissure radiale de 23 mm sur un disque de l''essieu 2 ; disque remplacé', NULL),
    ('OT-2026-0042', 4, 'Visite de niveau 3', '2026-01-20', '2026-01-23', 'terminé', 'Capteurs de vitesse des essieux 1, 2 et 3 remplacés', NULL),
    ('OT-2026-0108', 9, 'Remplacement du capteur de vitesse', '2026-02-11', '2026-02-11', 'terminé', 'Signal de vitesse irrégulier sur l''essieu 2', NULL),
    ('OT-2026-0175', 12, 'Visite de niveau 1', '2026-03-04', '2026-03-04', 'terminé', 'Capteur de vitesse de l''essieu 4 remplacé', NULL),
    ('OT-2026-0301', 15, 'Visite de niveau 3', '2026-04-15', '2026-04-18', 'terminé', 'Capteurs de vitesse des quatre essieux remplacés', NULL),
    ('OT-2026-0790', 4, 'Remplacement du capteur de vitesse', '2026-10-02', '2026-10-02', 'terminé', 'Jeu du capteur de l''essieu 2 sur son support, défauts d''antienrayage', NULL),
    ('OT-2026-0802', 15, 'Remplacement du capteur de vitesse', '2026-10-09', '2026-10-09', 'terminé', 'Jeu du capteur de l''essieu 3 sur son support, défauts d''antienrayage', NULL),
    ('OT-2026-0855', 3, 'Visite de niveau 1', '2026-11-05', '2026-11-05', 'terminé', NULL, NULL),
    ('OT-2026-0866', 9, 'Visite de niveau 2', '2026-11-10', '2026-11-11', 'terminé', 'Jeu du capteur de vitesse de l''essieu 2 ; capteur remplacé', NULL),
    ('OT-2026-0871', 12, 'Visite de niveau 2', '2026-11-14', NULL, 'reporté', 'Capteur de vitesse CV-2210 en commande, livraison annoncée le 21 novembre 2026', 'RI-2026-0871'),
    ('OT-2026-0874', 7, 'Contrôle après freinage d''urgence', '2026-11-18', '2026-11-18', 'terminé', NULL, 'RI-2026-0874'),
    ('OT-2026-0879', 16, 'Visite de niveau 2', '2026-11-20', NULL, 'ouvert', NULL, NULL);

INSERT INTO capteurs_poses (numero_serie, reference, lot, rame, essieu, pose_le, ordre_travail) VALUES
    ('S-1411-001', 'CV-2210', '2014-11', 1, 1, '2015-02-01', NULL),
    ('S-1411-002', 'CV-2210', '2014-11', 1, 2, '2015-02-01', NULL),
    ('S-1411-003', 'CV-2210', '2014-11', 1, 3, '2015-02-01', NULL),
    ('S-1411-004', 'CV-2210', '2014-11', 1, 4, '2015-02-01', NULL),
    ('S-1411-005', 'CV-2210', '2014-11', 2, 1, '2015-04-01', NULL),
    ('S-1411-006', 'CV-2210', '2014-11', 2, 2, '2015-04-01', NULL),
    ('S-2406-001', 'CV-2210', '2024-06', 2, 3, '2024-09-12', 'OT-2024-0611'),
    ('S-1411-007', 'CV-2210', '2014-11', 2, 4, '2015-04-01', NULL),
    ('S-1411-008', 'CV-2210', '2014-11', 3, 1, '2015-06-01', NULL),
    ('S-1411-009', 'CV-2210', '2014-11', 3, 2, '2015-06-01', NULL),
    ('S-1411-010', 'CV-2210', '2014-11', 3, 3, '2015-06-01', NULL),
    ('S-1411-011', 'CV-2210', '2014-11', 3, 4, '2015-06-01', NULL),
    ('S-2511-001', 'CV-2210', '2025-11', 4, 1, '2026-01-20', 'OT-2026-0042'),
    ('S-2603-001', 'CV-2210', '2026-03', 4, 2, '2026-10-02', 'OT-2026-0790'),
    ('S-2511-002', 'CV-2210', '2025-11', 4, 3, '2026-01-20', 'OT-2026-0042'),
    ('S-1411-012', 'CV-2210', '2014-11', 4, 4, '2015-08-01', NULL),
    ('S-1411-013', 'CV-2210', '2014-11', 5, 1, '2015-10-01', NULL),
    ('S-1411-014', 'CV-2210', '2014-11', 5, 2, '2015-10-01', NULL),
    ('S-1411-015', 'CV-2210', '2014-11', 5, 3, '2015-10-01', NULL),
    ('S-1411-016', 'CV-2210', '2014-11', 5, 4, '2015-10-01', NULL),
    ('S-1411-017', 'CV-2210', '2014-11', 6, 1, '2015-12-01', NULL),
    ('S-1411-018', 'CV-2210', '2014-11', 6, 2, '2015-12-01', NULL),
    ('S-1411-019', 'CV-2210', '2014-11', 6, 3, '2015-12-01', NULL),
    ('S-1411-020', 'CV-2210', '2014-11', 6, 4, '2015-12-01', NULL),
    ('S-2406-002', 'CV-2210', '2024-06', 7, 1, '2024-11-05', 'OT-2024-0702'),
    ('S-1510-001', 'CV-2210', '2015-10', 7, 2, '2016-02-01', NULL),
    ('S-1510-002', 'CV-2210', '2015-10', 7, 3, '2016-02-01', NULL),
    ('S-1510-003', 'CV-2210', '2015-10', 7, 4, '2016-02-01', NULL),
    ('S-1510-004', 'CV-2210', '2015-10', 8, 1, '2016-04-01', NULL),
    ('S-1510-005', 'CV-2210', '2015-10', 8, 2, '2016-04-01', NULL),
    ('S-1510-006', 'CV-2210', '2015-10', 8, 3, '2016-04-01', NULL),
    ('S-1510-007', 'CV-2210', '2015-10', 8, 4, '2016-04-01', NULL),
    ('S-1510-008', 'CV-2210', '2015-10', 9, 1, '2016-06-01', NULL),
    ('S-2603-002', 'CV-2210', '2026-03', 9, 2, '2026-11-10', 'OT-2026-0866'),
    ('S-1510-009', 'CV-2210', '2015-10', 9, 3, '2016-06-01', NULL),
    ('S-1510-010', 'CV-2210', '2015-10', 9, 4, '2016-06-01', NULL),
    ('S-1510-011', 'CV-2210', '2015-10', 10, 1, '2016-08-01', NULL),
    ('S-1510-012', 'CV-2210', '2015-10', 10, 2, '2016-08-01', NULL),
    ('S-1510-013', 'CV-2210', '2015-10', 10, 3, '2016-08-01', NULL),
    ('S-1510-014', 'CV-2210', '2015-10', 10, 4, '2016-08-01', NULL),
    ('S-1510-015', 'CV-2210', '2015-10', 11, 1, '2016-10-01', NULL),
    ('S-2406-003', 'CV-2210', '2024-06', 11, 2, '2025-02-18', 'OT-2025-0118'),
    ('S-1510-016', 'CV-2210', '2015-10', 11, 3, '2016-10-01', NULL),
    ('S-1510-017', 'CV-2210', '2015-10', 11, 4, '2016-10-01', NULL),
    ('S-1510-018', 'CV-2210', '2015-10', 12, 1, '2016-12-01', NULL),
    ('S-1510-019', 'CV-2210', '2015-10', 12, 2, '2016-12-01', NULL),
    ('S-1510-020', 'CV-2210', '2015-10', 12, 3, '2016-12-01', NULL),
    ('S-2511-003', 'CV-2210', '2025-11', 12, 4, '2026-03-04', 'OT-2026-0175'),
    ('S-1610-001', 'CV-2210', '2016-10', 13, 1, '2017-02-01', NULL),
    ('S-1610-002', 'CV-2210', '2016-10', 13, 2, '2017-02-01', NULL),
    ('S-1610-003', 'CV-2210', '2016-10', 13, 3, '2017-02-01', NULL),
    ('S-1610-004', 'CV-2210', '2016-10', 13, 4, '2017-02-01', NULL),
    ('S-1610-005', 'CV-2210', '2016-10', 14, 1, '2017-04-01', NULL),
    ('S-1610-006', 'CV-2210', '2016-10', 14, 2, '2017-04-01', NULL),
    ('S-1610-007', 'CV-2210', '2016-10', 14, 3, '2017-04-01', NULL),
    ('S-1610-008', 'CV-2210', '2016-10', 14, 4, '2017-04-01', NULL),
    ('S-2511-004', 'CV-2210', '2025-11', 15, 1, '2026-04-15', 'OT-2026-0301'),
    ('S-2511-005', 'CV-2210', '2025-11', 15, 2, '2026-04-15', 'OT-2026-0301'),
    ('S-2603-003', 'CV-2210', '2026-03', 15, 3, '2026-10-09', 'OT-2026-0802'),
    ('S-2511-006', 'CV-2210', '2025-11', 15, 4, '2026-04-15', 'OT-2026-0301'),
    ('S-1610-009', 'CV-2210', '2016-10', 16, 1, '2017-08-01', NULL),
    ('S-1610-010', 'CV-2210', '2016-10', 16, 2, '2017-08-01', NULL),
    ('S-1610-011', 'CV-2210', '2016-10', 16, 3, '2017-08-01', NULL),
    ('S-2406-004', 'CV-2210', '2024-06', 16, 4, '2025-04-22', 'OT-2025-0240'),
    ('S-1610-012', 'CV-2210', '2016-10', 17, 1, '2017-10-01', NULL),
    ('S-1610-013', 'CV-2210', '2016-10', 17, 2, '2017-10-01', NULL),
    ('S-1610-014', 'CV-2210', '2016-10', 17, 3, '2017-10-01', NULL),
    ('S-1610-015', 'CV-2210', '2016-10', 17, 4, '2017-10-01', NULL),
    ('S-1610-016', 'CV-2210', '2016-10', 18, 1, '2017-12-01', NULL),
    ('S-1610-017', 'CV-2210', '2016-10', 18, 2, '2017-12-01', NULL),
    ('S-1610-018', 'CV-2210', '2016-10', 18, 3, '2017-12-01', NULL),
    ('S-1610-019', 'CV-2210', '2016-10', 18, 4, '2017-12-01', NULL);
