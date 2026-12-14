FROZEN_INFOHASHES = {
    "single-empty": (
        "4952c3ade835e749c86752fec988b9813b29547c",
        "2bc5780d1e9c3722dd3e378ef06014cf4a82087f106adbbb952731983dcc4170",
    ),
    "single-one-byte": (
        "d77a180865b35c7be35b343ade9e4d7f6c0eafe1",
        "73986a3f19dc1f34ebc331a9d7af092fcbc0a7ac8aee55823f61a0b89957e035",
    ),
    "single-under-one-block": (
        "5bbd7eb1f0c292bfb93428e32c6f7dc3c6c1a2b6",
        "b02d2ebd47768b8f0a28f04a36494229751a71fd2f58a88311d23cd09c263601",
    ),
    "single-exactly-one-block": (
        "60ed708ea89b57a77c47a3f978eaba059fb5a0f4",
        "ea2119535df358397553fe3791b484d2262561ef47b7f681a4f61e964e6bf1a9",
    ),
    "single-one-byte-over-a-block": (
        "9b56f8d5db2c41f8fb48a8da48c70816a21acc19",
        "b9e9e88848cdc2e9d224d7869dd7cad0736dbfc909bed95cc6f87beb85f6b7bf",
    ),
    "single-one-byte-under-a-piece": (
        "3a1a289bbb4834cb97eec4630d3d066e22525be0",
        "47376f65aaee51c66d3021c7961e4e5a10a9f22037f048a9665b8490480d5735",
    ),
    "single-exactly-one-piece": (
        "a6878c2a7e2d09e458439fbc41e787a04992618d",
        "f3bee9d581b3c50756a15bd28d5b28c21a2d70b60976260a7448b1147cb3fdca",
    ),
    "single-one-byte-over-a-piece": (
        "1524408846e3a70549e0fc70c972a9fef1936856",
        "7e83c42064b00fef8f7f1a345133a91aba5c94ac14b98e881b4d59f23b7365eb",
    ),
    "single-whole-pieces": (
        "21a48b30bf2d990c45f3ade0632faede870bf37f",
        "2fe3ab024bab08b99eb0514a7d46e54901d26fbd6699c4bc3dc866ab52a93de7",
    ),
    "single-not-block-aligned": (
        "19f10520bd659e6b4c3f4b8207310510762c6bc1",
        "09303aaee6aa6aa0e2562c84c031585e1faa05d46a422ad7ecd83476cad87de3",
    ),
    "single-odd-piece-count-block-aligned": (
        "1492b79077b2cb1f335009db82b37f052e2e7ea3",
        "9f4aad89d2f6507de3d93c361d24867d6f0f6f80c4f38662de2887092031f8be",
    ),
    "multi-mixed": (
        "786620208477cdc801d19cb57101b970f3b4de64",
        "4d4a64a1de121288dfe89b87f3fb36d78164c9a1852041d4198b48d5b0ae0dd4",
    ),
    "multi-mixed-through-cdn-redirect": (
        "f408610018a26f84710ceb41f693053e66910810",
        "0e8da8758b539155a3ba3fcb228c5716d29f6a1c306104adeb5486b286542f7d",
    ),
    "multi-every-boundary": (
        "70761b450099248f5953773276c9a18c3d0579e0",
        "c79ffab11b86c78bc72c36ba75d79710d66c899eb15364afcd175340c8b78741",
    ),
    "multi-equal-pads": (
        "853ffcd79d4be93bcac6af95245e60690f92bfa5",
        "57b86a199ccd28e6d5b600f0402f95b078efc76c013fd54786f5b3b504b4446f",
    ),
    "multi-all-empty": (
        "a710c6e7ee4856bf8534269c722250f0e081f920",
        "143f199b91c7148be57ee692fff977c10d3034886cccababdb7128694b00d547",
    ),
    "multi-empty-first-and-last": (
        "5f0543afda4ff6b95ffe7e51af1d396bb831b164",
        "26704bdd19c691741292f8183f9ac0b58a482210b77e131dd499d8add47ef61c",
    ),
    "multi-last-file-ends-on-piece": (
        "c414b5342b7851b950b81d69d5145e04d1435a89",
        "14e4e8a5afd851325462ca83c9824c064a5faec2ba882caec962ca3b36dee220",
    ),
    "multi-nested-paths-in-shuffled-job-order": (
        "990d11d0714dbaa80b2b3ca7e237d1e24b913a77",
        "5bf4f7be713f3472217ff256914b2b47ce5c234b9343fa0429f66bf4193db5a9",
    ),
    "span-one-byte": (
        "a4138d76e6840090b3eef6c2fa659b94a487d433",
        "36b3e5703f4fe6d66245281a1b939166c1be6f8beaf4d73b12722e575c949364",
    ),
    "span-one-block": (
        "0fdd24afec5b647c8e2340c9b7110d4f8512c44a",
        "16e6f43dd199e80b029604fd1a4aa7620a0e48f9c61d9bae1c1e0dc41de291fb",
    ),
    "span-half-a-piece": (
        "10958bae557c2a0882f7e7a2839e01a4da401d09",
        "9175b7e5edb9a5bd812d7d715af70d37a04c7742936440df0ca9e117a565e227",
    ),
    "span-exactly-a-piece": (
        "9d5bbf665331df252c66794cf9b64f96bde4f11d",
        "255b65183efab032eb0e18d1c0eb48d06f627e0e96b3b68a411c846615c896c7",
    ),
    "span-two-pieces": (
        "365c0054ef3815a8ce6cfdf4d0c72271df963ba7",
        "57544ae55aaac885e39079157f8c62f25cb76ef2e918e09604d0aba8030e8b32",
    ),
    "span-larger-than-the-file": (
        "fcea451cfb05bb958a591091dc7ca2065d5be6df",
        "aadd73781f84004a09fdf8ce89c4cc3d142394fdbe34b974539bc718b5532960",
    ),
    "span-one-and-a-half-pieces": (
        "78772b54096e4a670acaae9cb3212f764065b5cf",
        "08d745adeb6f1c50919a2d16b9b1d1f82e0eae4929240d0c390fdc47c8d2c0f1",
    ),
    "span-a-piece-and-a-block": (
        "f9d2c55f3a4c66764eff48e579ea9ac21e696cfd",
        "3b75a0ff3539bb0cff82b38ac4392c1a3b9306a8e8de29c085bfc41d2dfe30dc",
    ),
    "span-a-piece-and-a-byte": (
        "84c2324ccd21e23f3912337d4a8f6264ec0190c2",
        "4bac99d903f7109aecda18334edf171d60c7ca5edade187deaefdee9279a6696",
    ),
    "piece-length-256-kib": (
        "954b53279c3e63ef9543e02256d5cb2b762194b8",
        "48c8d3ef393801813c6433a293a051a4d635d6ff671ac7d977a681f8cd275a81",
    ),
    "piece-length-512-kib": (
        "01764a178b9cb3aa00882119471cfe3f0b6f8476",
        "d4655e71de88b77a8d1702caefcd97be7b6b41743c64984d372788635d803c64",
    ),
    "piece-length-1024-kib": (
        "ede3e2035a1928afd90f3115530c0a70b86e644a",
        "a63ec48a90532227ce3652159298c792efa8de856ac2986076a8d5a99a00b66a",
    ),
    "piece-length-2048-kib": (
        "5ff2a3fbcdcee49a8651182294840f760c70f8fe",
        "9ba403dfb119436817716701d2ccca2634ff0b64888470f00583bca121bade38",
    ),
    "piece-length-4096-kib": (
        "1427310df1368ffc91d6a11d241227c6b538d4a6",
        "c2757f1ee43d7f657974aec7a35f85e31776ef7300340c955595cf5a67a1b76b",
    ),
    "piece-length-8192-kib": (
        "f51cba0c746242e72240ef393920e4444920d4da",
        "bc48d3c60c486c1584d95b65a4ef38c3995b813c92dd15093e000b6ffca04177",
    ),
    "piece-length-16384-kib": (
        "542655227382ae933e73c4a00790f9ad71f2ab77",
        "a9144f1df1c7dd71640835a95e146df87a552d006b2334ef833dbcb3c057d3c4",
    ),
    "piece-length-32768-kib": (
        "e90e1c0b6e18a7c42c3dd57c74854d01b0489bc4",
        "5c612b74dead3f68bf375d4d3e81dbd305cc4c44b7a11dbcea9414d823e64d9e",
    ),
    "piece-length-65536-kib": (
        "13c62c585ee99507c6e28c7adfd0aded0feb5eb5",
        "1fec1c956779bf1da421c984807e7b7160cde45e76f554c2be2f93946b1d7ea5",
    ),
    "piece-length-131072-kib": (
        "0e8778881259501b41ce99d40e206ac25c4036f9",
        "8d169247a571ee8a79b2a3480606c2d995c22a75ee4203f2587f10a388fb8eb6",
    ),
    "piece-length-262144-kib": (
        "10bd233c4e4d9737a7f8ffc33d5a3bfb5a27ece9",
        "6fde3217a75356e369222a32f677c271b5831feef20d2a2c120a6c77ccc2a3c0",
    ),
}
