"""Package Manager — embeds the real equestria-os-package-manager UI."""

from embedded_module import EmbeddedAppModule
from platform_profile import Feature


class PackageManagerModule(EmbeddedAppModule):
    module_id = "mod_package_manager"
    required_features = (Feature.PACKAGES,)   # SteamOS: страницы нет совсем
    display_name_key = "module.packages.name"
    description_key = "module.packages.desc"
    category = "software"
    icon = "📦"
    sort_order = 20
    required_binary = "/usr/bin/equestria-os-package-manager"
    package_name = "equestria-os-package-manager"

    lib_dir = "/opt/equestria-os/equestria-os-package-manager"
    main_file = "main.py"
    main_class = "main_app"
