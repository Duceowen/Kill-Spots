"""Fixed places Kill Spots always checks when they are in range."""

# system -> (engineer, position)
ENGINEERS = {
    "Achenar": ("Tiana Fortune", (67.5, -119.46875, 24.84375)),
    "Alioth": ("Bill Turner", (-33.65625, 72.46875, -20.65625)),
    "Arque": ("Professor Palin", (66.5, 38.0625, 61.125)),
    "Asura": ("Petra Olmanova", (-9550.28125, -916.65625, 19816.1875)),
    "Aurai": ("Jude Navarro", (0.9375, -47.8125, 46.28125)),
    "Bayan": ("Yarden Bond", (-19.96875, 117.625, -90.46875)),
    "Beta-3 Tucani": ("The Sarge", (32.25, -55.1875, 23.875)),
    "Candiaei": ("Oden Geiger", (-113.5, -4.9375, 66.84375)),
    "Capoya": ("Kit Fowler", (-60.65625, 82.4375, -45.0625)),
    "Deciat": ("Felicity Farseer", (122.625, -0.8125, -47.28125)),
    "Deriso": ("Baltanos", (-9520.3125, -909.5, 19808.75)),
    "Desy": ("Eleanor Bresa", (-9534.21875, -912.21875, 19792.375)),
    "Einheriar": ("Yi Shen", (-9557.8125, -880.1875, 19801.5625)),
    "Eurybia": ("Liz Ryder", (51.40625, -54.40625, -30.5)),
    "Giryak": ("Juri Ishmaak", (14.6875, 27.65625, 108.65625)),
    "Jolapa": ("Wellington Beck", (100.1875, -41.34375, -78)),
    "Khun": ("Elvira Martuuk", (-171.59375, 19.96875, -56.96875)),
    "Kojeara": ("Rosa Dayette", (-9513.09375, -908.84375, 19814.28125)),
    "Kuk": ("Selene Jean", (-21.28125, 69.09375, -16.3125)),
    "Kuwemaki": ("Hera Tani", (134.65625, -226.90625, -7.8125)),
    "Laksak": ("Lei Cheung", (-21.53125, -6.3125, 116.03125)),
    "Leesti": ("Didi Vatermann", (72.75, 48.75, 68.25)),
    "Los": ("Etienne Dorn", (-9509.34375, -886.3125, 19820.125)),
    "Luchtaine": ("Mel Brandon", (-9523.3125, -914.46875, 19825.90625)),
    "Meene": ("Ram Tah", (118.78125, -56.4375, -97.1875)),
    "Muang": ("Broo Tarquin", (17.03125, -172.78125, -3.46875)),
    "Orishis": ("Domino Green", (-31, 93.96875, -3.5625)),
    "Shenve": ("Chloe Sedesi", (351.96875, -373.46875, -711.09375)),
    "Shinrarta Dezhra": ("Lori Jameson", (55.71875, 17.59375, 27.15625)),
    "Shou Xing": ("Terra Velasquez", (-16.28125, -44.53125, 94.375)),
    "Siris": ("Hero Ferrari", (131.0625, -73.59375, -11.25)),
    "Sirius": ("Marco Qwent", (6.25, -1.28125, -5.75)),
    "Sol": ("Colonel Bris Dekker", (0, 0, 0)),
    "Tir": ("Marsha Hicks", (-9532.9375, -923.4375, 19799.125)),
    "Wolf 397": ("Tod 'The Blaster' McQuinn", (40, 79.21875, -10.40625)),
    "Wyrd": ("The Dweller", (-11.625, 31.53125, -3.9375)),
    "Xuane": ("Uma Laszlo", (93.875, -9.25, -32.53125)),
    "Yoru": ("Zacariah Nemo", (97.875, -86.90625, 64.125)),
}

# Busy systems people visit for other reasons.
HUBS = {
    "Diaguandri": (-41.0625, -62.15625, -103.25),
    "Colonia": (-9530.5, -910.28125, 19808.125),
}

PLACES = {**HUBS, **{system: pos for system, (_, pos) in ENGINEERS.items()}}
