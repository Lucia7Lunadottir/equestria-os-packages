"""Mirror Manager — embeds the real pg-rankmirrors UI."""

from embedded_module import EmbeddedAppModule
from platform_profile import Feature


class MirrorsModule(EmbeddedAppModule):
    module_id = "mod_mirrors"
    required_features = (Feature.PACKAGES,)   # SteamOS: страницы нет совсем
    display_name_key = "module.mirrors.name"
    description_key = "module.mirrors.desc"
    category = "system"
    icon = "🌐"
    sort_order = 20
    required_binary = "/usr/bin/pg-rankmirrors"
    package_name = "pg-rankmirrors"

    lib_dir = "/opt/equestria-os/pg-rankmirrors"
    main_file = "main.py"
    main_class = "main_app"
