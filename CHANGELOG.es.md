# Registro de cambios

Qué cambia para quien usa este módulo, una sección por versión publicada, la más reciente primero. El encabezado es la etiqueta de git. Traducción de `CHANGELOG.md`; si difieren, manda el inglés.

## owl1-3.0.80_owl2-3.0.80_owl3-3.0.80 (2027-01-01)

- Importar un mapa o sus restricciones dice qué campos del fichero no se conocen aquí.
- Un perfil, una persona, un selector o una cuenta confidencial que se rechaza ya no para la importación: se dice, y el resto entra.

## owl1-3.0.79_owl2-3.0.79_owl3-3.0.79 (2026-12-30)

- Tablero de grupos: soltar un grupo en un perfil que ya lo tenía dejaba la tarjeta repetida, los siguientes movimientos sin guardar y un aviso de descartar cambios. Ahora se mueve igual que la tarjeta de una persona.
- Tras mover una tarjeta se vuelven a leer el tablero y las cifras del panel izquierdo.

## owl1-3.0.78_owl2-3.0.78_owl3-3.0.78 (2026-12-30)

- La ficha de una persona o de un perfil del mapa en vigor avisa de cambios pendientes solo cuando los hay.
- La ficha de una salvaguarda ya no enseña avisos fijos.

## owl1-3.0.77_owl2-3.0.77_owl3-3.0.77 (2026-12-30)

- Salvaguarda nueva, apagada hasta que la encienda un mapa: Solo contabilidad lee toda la contabilidad. Quien factura sin las funciones de contabilidad ya no lee nóminas, bancos ni facturas de proveedor ajenas; conserva las de cliente, las suyas y los pagos de estas.
- Salvo quien tenga, un campo nuevo de las salvaguardas: los grupos que quedan fuera. Sin él funcionan como antes.

## owl1-3.0.76_owl2-3.0.76_owl3-3.0.76 (2026-12-30)

- Borrar un perfil, copiar sobre un mapa o deshacer sus cambios ya no falla justo después de poner en vigor un mapa con preguntas.
- Odoo 20: importar un mapa o sus restricciones desde un fichero funciona.

## owl1-3.0.75_owl2-3.0.75_owl3-3.0.75 (2026-12-30)

- Ayuda más corta en Estricto con los exentos.

## owl1-3.0.74_owl2-3.0.74_owl3-3.0.74 (2026-12-30)

- Estricto con los exentos, una opción nueva en cada mapa, desmarcada de fábrica. Marcada: un administrador de Ajustes solo ve la información confidencial si se la da un perfil del mapa, y ponerlo en vigor se la quita a los demás. Desmarcada: quien no está en ningún perfil conserva lo que tiene, como hasta ahora.
- Los tableros guardan el orden que des a los perfiles: un perfil vacío ya no se va al final, y los que oculta un filtro se quedan en su sitio.
- Las filas del panel izquierdo de los tableros se arrastran arriba y abajo para cambiar ese orden.
- Al importar un mapa, su primer perfil sigue siendo el primero; podía acabar el último.

## owl1-3.0.72_owl2-3.0.72_owl3-3.0.72 (2026-12-30)

- Copiar sobre un mapa que ya tiene trabajo guarda antes ese mapa como otro, para no perder nada si se copia lo que no era.
- Copiar del histórico avisa antes cuando un registro no lleva el mapa (los anteriores a la 3.0.70): sus perfiles se rehacen con otros nombres.
- Tras copiar sobre el mapa en vigor, la ventana dice persona por persona qué queda pendiente: quién recibiría o perdería qué grupos.

## owl1-3.0.71_owl2-3.0.71_owl3-3.0.71 (2026-12-30)

- Exportar restricciones e Importar restricciones, en las Herramientas de cualquier mapa: viajan solo sus salvaguardas, cuentas confidenciales y contactos confidenciales, para probarlas aparte de los perfiles. Al importar se añaden al mapa que elijas y sus perfiles, grupos y personas quedan como están; quitar lo que el fichero no tiene es una opción.

## owl1-3.0.70_owl2-3.0.70_owl3-3.0.70 (2026-12-30)

- Cancelar cambios pendientes, en las Herramientas del mapa en vigor: el mapa vuelve a como estaba la última vez que se aplicó, después de decir uno a uno qué se deshace. En un mapa que no está en vigor, Descartar cambios hace lo mismo y Dar por bueno fija el punto al que se vuelve. Los permisos de nadie cambian en Odoo.
- El histórico guarda también el mapa que se puso en vigor, con sus perfiles: Copiar sobre un mapa trae ese mapa como estaba, o lo que Odoo tenía justo antes, a elegir.
- Importar un mapa ya no deja fuera a las personas exentas: Ver información confidencial sigue a su perfil desde la 3.0.68.

## owl1-3.0.69_owl2-3.0.69_owl3-3.0.69 (2026-12-30)

- Odoo 14 y 15: el tablero Usuarios vuelve a abrirse cuando hay personas exentas (la 3.0.68 lo dejaba en blanco con un error).

## owl1-3.0.68_owl2-3.0.68_owl3-3.0.68 (2026-12-29)

- Ver información confidencial sigue al perfil también para las personas exentas (administradores de Ajustes): si están en un perfil del mapa, ponerlo en vigor les da la llave o se la quita; nada más suyo cambia, y una persona exenta que no está en ningún perfil se queda con lo que tiene.
- En el tablero Usuarios, una tarjeta de exento se arrastra a un perfil para meter a la persona, y a una persona exenta se la puede sacar del mapa como a cualquiera.

## owl1-3.0.67_owl2-3.0.67_owl3-3.0.67 (2026-12-28)

- Primera versión pública. Mapas de permisos: perfiles de grupos, cada persona en un perfil (o uno por empresa), los grupos de más de cada persona se guardan, y un histórico de lo que tenía Odoo cada vez que un mapa se pone en vigor.
- Varias empresas: cada perfil se puede limitar a unas empresas; poner el mapa en vigor fija las empresas de cada persona y recorta cada grupo a las empresas donde la persona lo tiene.
- Las salvaguardas y los selectores solo recortan, en todas las versiones de Odoo: nunca amplían lo que otro grupo ya ve, y quien lee un modelo solo por selectores lee, agrupa y exporta solo los campos que dice el selector.
- La IA que nombra perfiles y redacta las preguntas antes de poner un mapa en vigor es solo para administradores.
