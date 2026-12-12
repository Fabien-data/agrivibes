"""Sinhala words for the language layer, checked by a native speaker. Edit here; both translation prompts use them.

A Python module, not a data file, because the Docker image installs the package without its source tree.
"""

# The farm terms a general translator is most likely to get wrong, English -> Sinhala.
GLOSSARY = {
    "paddy field": "කුඹුර",
    "paddy": "වී",
    "fertiliser": "පොහොර",
    "urea": "යූරියා",
    "top dressing": "මතුපිට පොහොර යෙදීම",
    "rain": "වැස්ස",
    "leaf blast": "කොළ පාළුව",
    "spray": "ඉසීම",
    "yellow leaves": "කහ වූ කොළ",
    "harvest": "අස්වනු නෙළීම",
}

# Dates in answers name the month in English; the Sinhala answer must keep it, in either language.
SINHALA_MONTHS = {
    "January": "ජනවාරි",
    "February": "පෙබරවාරි",
    "March": "මාර්තු",
    "April": "අප්‍රේල්",
    "May": "මැයි",
    "June": "ජූනි",
    "July": "ජූලි",
    "August": "අගෝස්තු",
    "September": "සැප්තැම්බර්",
    "October": "ඔක්තෝබර්",
    "November": "නොවැම්බර්",
    "December": "දෙසැම්බර්",
}
