def get_available_services(provision):
    services = {}

    if provision.port:
        services["web"] = provision.port

    if provision.port2:
        services["api"] = provision.port2

    if provision.port3:
        services["api2"] = provision.port3

    return services