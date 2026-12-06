"""Software Center — embeds the real equestria-os-software-center UI."""

from embedded_module import EmbeddedAppModule
from platform_profile import Feature


class SoftwareCenterModule(EmbeddedAppModule):
    module_id = "mod_software_center"
    required_features = (Feature.PACKAGES,)   # SteamOS: страницы нет совсем
    display_name_key = "module.software_center.name"
    description_key = "module.software_center.desc"
    category = "software"
    icon = "🏪"
    sort_order = 10
    required_binary = "/usr/bin/equestria-os-software-center"
    package_name = "equestria-os-software-center"

    lib_dir = "/opt/equestria-os/equestria-os-software-center"
    main_file = "main.py"
    main_class = "main_app"
