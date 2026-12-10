"""Table definitions as the plugin itself created them (schema version 23), so
fixtures have the same columns, defaults and NOT NULL rules as a real database."""

EXPOSURETEMPLATE = """
CREATE TABLE `exposuretemplate` (
    `Id`            INTEGER NOT NULL,
    `profileId`     TEXT NOT NULL,
    `name`          TEXT NOT NULL,
    `filtername`    TEXT NOT NULL,
    `gain`          INTEGER,
    `offset`        INTEGER,
    `bin`           INTEGER,
    `readoutmode`   INTEGER,
    `twilightlevel` INTEGER,
    `moonavoidanceenabled`    INTEGER,
    `moonavoidanceseparation` REAL,
    `moonavoidancewidth`      INTEGER,
    `maximumhumidity`         REAL,
    defaultexposure REAL DEFAULT 60,
    moonrelaxscale REAL DEFAULT 0,
    moonrelaxmaxaltitude REAL DEFAULT 5,
    moonrelaxminaltitude REAL DEFAULT -15,
    moondownenabled INTEGER DEFAULT 0,
    ditherevery INTEGER DEFAULT -1,
    minutesOffset INTEGER DEFAULT 0,
    guid TEXT,
    PRIMARY KEY(`Id`)
);
"""
