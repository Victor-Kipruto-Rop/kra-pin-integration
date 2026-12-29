FROM mcr.microsoft.com/dotnet/sdk:10.0@sha256:20ea3ff66cb468380b277c332b64cf816a385e44179a11f43fbd9385de4b0f60 AS build
WORKDIR /src
COPY KraProxy.csproj packages.lock.json ./
RUN dotnet restore --locked-mode
COPY Catalog.cs CatalogRoute.cs Program.cs OscuClient.cs etims_oscu_endpoints.json ./
RUN dotnet publish --no-restore -c Release -o /out
FROM mcr.microsoft.com/dotnet/aspnet:10.0@sha256:482bca7e7729e4a3231f67968b91a9ae167943e8d9f1c9b3e8f4ec0216c3afeb
WORKDIR /app
COPY --from=build /out ./
USER $APP_UID
ENV PORT=8000
EXPOSE 8000
ENTRYPOINT ["dotnet", "KraProxy.dll"]
