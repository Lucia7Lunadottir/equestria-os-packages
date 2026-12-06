# equestria-pip: обёртки pip/pip3 раньше системных — для входа в консоль (TTY, ssh)
case ":${PATH}:" in
    *:/usr/lib/equestria-pip/bin:*) ;;
    *) PATH="/usr/lib/equestria-pip/bin:${PATH}"; export PATH ;;
esac
