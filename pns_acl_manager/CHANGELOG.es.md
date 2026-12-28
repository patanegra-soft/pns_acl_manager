# Registro de cambios

Qué cambia para quien usa este módulo, una sección por versión publicada, la más reciente primero. El encabezado es la etiqueta de git. Traducción de `CHANGELOG.md`; si difieren, manda el inglés.

## owl1-3.0.67_owl2-3.0.67_owl3-3.0.67 (2026-12-28)

- Primera versión pública. Mapas de permisos: perfiles de grupos, cada persona en un perfil (o uno por empresa), los grupos de más de cada persona se guardan, y un histórico de lo que tenía Odoo cada vez que un mapa se pone en vigor.
- Varias empresas: cada perfil se puede limitar a unas empresas; poner el mapa en vigor fija las empresas de cada persona y recorta cada grupo a las empresas donde la persona lo tiene.
- Las salvaguardas y los selectores solo recortan: nunca amplían lo que otro grupo ya ve, en ninguna versión de Odoo.
- Quien lee un modelo solo por selectores lee, agrupa y exporta solo los campos que dice el selector.
- La IA que nombra perfiles y redacta las preguntas antes de poner un mapa en vigor es solo para administradores.
