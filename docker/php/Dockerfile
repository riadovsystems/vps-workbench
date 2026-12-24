# PHP-FPM for all PHP sites of the stack. A site that needs its own version or extensions gets its own container instead.
FROM php:8.6.1-fpm-alpine

# After the build only the libraries that the extensions really load are kept; scanelf finds them. The last line fails
# if an extension does not load: PHP itself would only write a warning and start without it.
RUN set -eux; \
    apk add --no-cache --virtual .build $PHPIZE_DEPS \
        freetype-dev icu-dev libjpeg-turbo-dev libpng-dev libpq-dev libwebp-dev libzip-dev; \
    docker-php-ext-configure gd --with-freetype --with-jpeg --with-webp; \
    docker-php-ext-install -j"$(nproc)" gd intl mysqli pdo_mysql pdo_pgsql zip; \
    libraries="$(scanelf --needed --nobanner --format '%n#p' --recursive /usr/local/lib/php/extensions \
        | tr ',' '\n' | sort -u | awk 'system("[ -e /usr/local/lib/" $1 " ]") == 0 { next } { print "so:" $1 }')"; \
    apk add --no-cache --virtual .libraries $libraries; \
    apk del .build; \
    mv "$PHP_INI_DIR/php.ini-production" "$PHP_INI_DIR/php.ini"; \
    ! php -m 2>&1 | grep -i warning

COPY stack.ini $PHP_INI_DIR/conf.d/stack.ini
