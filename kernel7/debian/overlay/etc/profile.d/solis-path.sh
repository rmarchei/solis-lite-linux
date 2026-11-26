# Include /usr/local/sbin and /usr/sbin for interactive non-root shells so
# diagnostic tools like iw, ip, and solis-wifi work without full paths.
case ":$PATH:" in
	*:/usr/sbin:*) ;;
	*) PATH="$PATH:/usr/local/sbin:/usr/sbin:/sbin" ;;
esac
export PATH
