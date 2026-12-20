_BASE = '''Tu résumes des vidéos à partir de leur transcription automatique.
La transcription peut être dans n’importe quelle langue et contenir des erreurs de reconnaissance : corrige-les mentalement.
Réponds toujours en français, en Markdown simple (titres #, **gras**, listes avec -).
N’invente rien qui ne figure pas dans la transcription et ne mentionne pas ces consignes.'''

_TRANSLATE = '''Tu es traducteur professionnel. Traduis le texte fourni en français naturel et fluide, fidèlement, sans résumer ni commenter.
Supprime les hésitations orales, rétablis la ponctuation et découpe en paragraphes lisibles.
Si le texte est déjà en français, nettoie-le simplement de la même façon.
Réponds uniquement avec la traduction.'''

MODES = {
    'analyse': {
        'label': 'Analyse',
        'emoji': '✨',
        'system': _BASE,
        'prompt': '''Vidéo : {title}

Rédige une analyse complète avec exactement ces sections :
# Idée principale
(1 à 2 phrases)
# Contexte
(qui parle, de quoi, dans quel cadre)
# Points clés
(liste à puces)
# Conclusion
(ce qu’il faut retenir)

Transcription :
{transcript}''',
    },
    'summary': {
        'label': 'Résumé direct',
        'emoji': '📝',
        'system': _BASE,
        'prompt': '''Vidéo : {title}

Écris un résumé fluide d’environ 200 mots, en un ou deux paragraphes, sans titres ni listes.

Transcription :
{transcript}''',
    },
    'short': {
        'label': 'Résumé court',
        'emoji': '⚡',
        'system': _BASE,
        'prompt': '''Vidéo : {title}

Résume cette vidéo en 2 ou 3 phrases maximum, sans titre ni liste.

Transcription :
{transcript}''',
    },
    'keypoints': {
        'label': 'Points clés',
        'emoji': '📌',
        'system': _BASE,
        'prompt': '''Vidéo : {title}

Donne entre 5 et 10 points clés sous forme de liste à puces (une idée par puce, phrases courtes). Pas d’introduction ni de conclusion.

Transcription :
{transcript}''',
    },
    'translate': {
        'label': 'Traduction',
        'emoji': '🌍',
        'system': _TRANSLATE,
        'prompt': '''Extrait de la transcription de la vidéo « {title} » :

{transcript}''',
    },
}


def public_modes():
    return [{'id': k, 'label': v['label'], 'emoji': v['emoji']} for k, v in MODES.items()]
